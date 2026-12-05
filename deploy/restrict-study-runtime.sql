-- Apply as the production object owner. Keep normal research reads and writes.
REVOKE DELETE ON TABLE
    public.study_pilot_assignment,
    public.study_pilot_fixed_assignment,
    public.study_pilot_fixed_topic,
    public.study_pilot_full_review,
    public.study_pilot_lesson_link,
    public.study_pilot_participant,
    public.study_pilot_participation_event,
    public.study_pilot_run,
    public.study_pilot_topic
FROM pdr_live_app;
