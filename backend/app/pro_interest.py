"""First-party interest signals from the PRO entry points."""
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel

from .accounts import lock_member, research_access
from .identity import has_school_access


Feature = Literal['explanations', 'video', 'ai_review']
Source = Literal['quiz', 'exam_review', 'practice_review', 'theory_home', 'video_link',
                 'tests_home', 'theory_section', 'review_link']
Placement = Literal['locked_modal', 'tests_home', 'cabinet']
FEATURE_SOURCES = {
    'explanations': {'quiz', 'exam_review', 'practice_review'},
    'video': {'theory_home', 'video_link'},
    'ai_review': {'tests_home', 'theory_section', 'review_link'},
}
ACTION_COLUMNS = {
    'buy': 'buy_clicked_at', 'contact': 'contact_opened_at', 'dismiss': 'dismissed_at',
}
ACTIVE_LEARNER = """EXISTS (SELECT 1 FROM learning_attempt l
    WHERE l.profile_id=a.id AND l.answered_at>=now()-interval '14 days')"""
HIGH_INTEREST = f"(a.role='learner' AND NOT (a.school_access AND (a.school_until IS NULL OR a.school_until>now())) AND {ACTIVE_LEARNER} AND (recent_clicks>=3 OR recent_features>=2))"


class LockedClick(BaseModel):
    event_id: UUID
    feature_key: Feature
    source_screen: Source
    personal_offer: bool = True


class OfferRequest(BaseModel):
    placement: Placement


def eligible_offer(conn, actor, placement):
    eligible = conn.execute(f"""SELECT 1 FROM learner_account a WHERE a.id=%s
        AND {ACTIVE_LEARNER}
        AND EXISTS (SELECT 1 FROM pro_interest_event e
            WHERE e.account_id=a.id AND e.clicked_at>=now()-interval '7 days'
            HAVING count(*)>=3 OR count(DISTINCT feature_key)>=2)
        AND NOT EXISTS (SELECT 1 FROM pro_interest_offer o WHERE o.account_id=a.id
            AND ((o.shown_at IS NOT NULL AND o.shown_at>=now()-interval '7 days')
                OR (o.shown_at IS NULL AND o.created_at>=now()-interval '5 minutes')))""", (actor['id'],)).fetchone()
    if not eligible:
        return None
    offer_id = uuid4()
    conn.execute('INSERT INTO pro_interest_offer(id,account_id,placement) VALUES (%s,%s,%s)',
                 (offer_id, actor['id'], placement))
    return offer_id


def interest_report(conn, feature, status, offset, limit, research_ids):
    return conn.execute(f"""WITH by_feature AS (
        SELECT account_id,feature_key,count(*) AS clicks,
            count(*) FILTER (WHERE clicked_at>=now()-interval '7 days') AS recent,
            max(clicked_at) AS last_interest,
            count(*) FILTER (WHERE modal_shown_at IS NOT NULL) AS shown,
            count(buy_clicked_at) AS buy_clicks,
            count(*) FILTER (WHERE dismissed_at IS NOT NULL AND buy_clicked_at IS NULL
                AND contact_opened_at IS NULL) AS dismissed
        FROM pro_interest_event GROUP BY account_id,feature_key
    ), totals AS (
        SELECT account_id,jsonb_object_agg(feature_key,clicks) AS features,
            sum(clicks)::bigint AS clicks,count(*) AS distinct_features,max(last_interest) AS last_interest,
            sum(recent)::bigint AS recent_clicks,count(*) FILTER (WHERE recent>0) AS recent_features,
            sum(shown)::bigint AS modal_shown,sum(buy_clicks)::bigint AS buy_clicks,sum(dismissed)::bigint AS dismissed
        FROM by_feature GROUP BY account_id
    ), interest AS (
        SELECT t.*,trim(concat_ws(' ',a.first_name,a.last_name)) AS name,
            (SELECT subject FROM account_identity WHERE account_id=a.id AND provider='email') AS email,
            (SELECT max(answered_at) FROM learning_attempt WHERE profile_id=a.id) AS last_training,
            ({HIGH_INTEREST}) AS high_interest,
            (SELECT max(o.shown_at) FROM pro_interest_offer o WHERE o.account_id=a.id) AS last_offer,
            conversions.after_modal,conversions.after_offer
        FROM totals t JOIN learner_account a ON a.id=t.account_id
        CROSS JOIN LATERAL (
            SELECT coalesce(bool_or(EXISTS (SELECT 1 FROM pro_interest_event e
                    WHERE e.account_id=a.id AND p.paid_at BETWEEN e.modal_shown_at AND e.modal_shown_at+interval '7 days')),false) AS after_modal,
                coalesce(bool_or(EXISTS (SELECT 1 FROM pro_interest_offer o
                    WHERE o.account_id=a.id AND p.paid_at BETWEEN o.shown_at AND o.shown_at+interval '7 days')),false) AS after_offer
            FROM liqpay_pro_order p WHERE p.account_id=a.id AND p.mode='live' AND p.state='paid'
        ) conversions
        WHERE a.deleted_at IS NULL AND a.id<>ALL(%s::uuid[]) AND (%s='all' OR jsonb_exists(t.features,%s))
            AND NOT EXISTS (SELECT 1 FROM study_pilot_participant p WHERE p.account_id=a.id)
    ) SELECT *, count(*) FILTER (WHERE modal_shown>0) OVER () AS modal_audience,
        count(*) FILTER (WHERE after_modal) OVER () AS modal_buyers,
        count(*) FILTER (WHERE last_offer IS NOT NULL) OVER () AS offer_audience,
        count(*) FILTER (WHERE after_offer) OVER () AS offer_buyers
    FROM interest
    WHERE CASE %s WHEN 'high' THEN high_interest WHEN 'offered' THEN last_offer IS NOT NULL
        WHEN 'converted' THEN after_offer ELSE true END
    ORDER BY last_interest DESC,account_id OFFSET %s LIMIT %s""", (list(research_ids), feature, feature, status, offset, limit + 1)).fetchall()


def install_pro_interest_routes(router, learning, member):
    @router.post('/pro-interest/click')
    def click(payload: LockedClick, request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        if payload.source_screen not in FEATURE_SOURCES[payload.feature_key]:
            raise HTTPException(422, 'Невідомий екран функції PRO')
        with store.pool.connection() as conn, conn.transaction():
            actor = lock_member(conn, request, actor)
            if has_school_access(actor,store) or research_access(actor):
                return {'offer_id': None}
            created = conn.execute("""INSERT INTO pro_interest_event(id,account_id,session_id,feature_key,source_screen)
                SELECT %s,%s,%s,%s,%s WHERE (SELECT count(*) FROM pro_interest_event
                    WHERE account_id=%s AND clicked_at>=now()-interval '1 hour')<120
                ON CONFLICT (id) DO NOTHING RETURNING id""",
                 (payload.event_id, actor['id'], actor['session_id'], payload.feature_key, payload.source_screen, actor['id'])).fetchone()
            return {'offer_id': eligible_offer(conn, actor, 'locked_modal') if created and payload.personal_offer else None}

    @router.post('/pro-interest/click/{event_id}/{action}')
    def update_click(event_id: UUID, action: Literal['buy','contact','dismiss'], request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        column = ACTION_COLUMNS[action]
        dismissal = '' if action == 'dismiss' else 'AND dismissed_at IS NULL'
        with store.pool.connection() as conn, conn.transaction():
            actor = lock_member(conn, request, actor)
            if research_access(actor):
                return {'ok': True}
            conn.execute(f'''UPDATE pro_interest_event SET {column}=coalesce({column},clock_timestamp())
                WHERE id=%s AND account_id=%s AND session_id=%s {dismissal}
                AND clicked_at>=now()-interval '1 day' ''', (event_id, actor['id'], actor['session_id']))
        return {'ok': True}

    @router.post('/pro-interest/offer')
    def offer(payload: OfferRequest, request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        if payload.placement == 'locked_modal':
            raise HTTPException(422, 'Пропозиція в модальному вікні потребує відкриття функції PRO')
        with store.pool.connection() as conn, conn.transaction():
            actor = lock_member(conn, request, actor)
            if has_school_access(actor,store) or research_access(actor):
                return {'offer_id': None}
            return {'offer_id': eligible_offer(conn, actor, payload.placement)}

    @router.post('/pro-interest/offer/{offer_id}/shown')
    def offer_shown(offer_id: UUID, request: Request, store=Depends(learning)):
        actor = member(request, store, write=True)
        with store.pool.connection() as conn, conn.transaction():
            actor = lock_member(conn, request, actor)
            if not has_school_access(actor,store) and not research_access(actor):
                conn.execute('''UPDATE pro_interest_offer SET shown_at=coalesce(shown_at,clock_timestamp())
                    WHERE id=%s AND account_id=%s AND created_at>=now()-interval '5 minutes' ''', (offer_id, actor['id']))
        return {'ok': True}

    @router.get('/admin/pro-interest')
    def admin_report(request: Request, store=Depends(learning), feature: Literal['all','explanations','video','ai_review']='all',
                     status: Literal['all','high','offered','converted']='all',
                     offset: int=Query(0, ge=0), limit: int=Query(25, ge=1, le=100)):
        member(request, store, admin=True)
        with store.pool.connection() as conn:
            rows = interest_report(conn, feature, status, offset, limit, getattr(store,'research_account_ids',()))
        keys = ('modal_audience', 'modal_buyers', 'offer_audience', 'offer_buyers')
        totals = {key: rows[0][key] if rows else 0 for key in keys}
        items = [{key: value for key, value in row.items() if key not in totals} for row in rows[:limit]]
        return {'items': items, 'has_more': len(rows) > limit, 'totals': totals}
