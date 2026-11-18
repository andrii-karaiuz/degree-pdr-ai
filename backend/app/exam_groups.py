"""Conservative PDF-heading pools, not an official per-question exam classifier."""
ROAD_CODES={str(n) for n in range(1,35) if n not in {8,16}}|{'8.1','8.2','16.1','16.2'}
SAFETY_CODES={'35','43','47','51','55','59','63'}
VEHICLE_CODES={'41','45','49','53','57','61'}
QUOTAS={'road_rules':10,'safety':4,'vehicle':4,'first_aid':2}
MAPPING_VERSION='pdf-heading-training-v1'


def group_for_topic(code,title):
    if code in ROAD_CODES:return 'road_rules'
    if code in SAFETY_CODES and ('БЕЗПЕ' in title.upper()):return 'safety'
    if code in VEHICLE_CODES and 'БУДОВА' in title.upper() and 'ТЕРМІНИ' in title.upper():return 'vehicle'
    if code=='37' and 'ДОМЕДИЧНО' in title.upper():return 'first_aid'
    return None
