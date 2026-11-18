"""Explicitly authorized key corrections, never inferred from OCR or keywords."""
CORRECTED_KEYS = {'33:293': 5, '56:17': 1}
USER_RETAINED_KEYS = {'53:37': 3}  # Open official-table discrepancy; not an official confirmation.

def corrected_event_answer(question, event):
    """Keep immutable erroneous evidence, accepting only this documented repair."""
    proof=question.get('answer_evidence',{}).get('authorized_correction',{})
    if (question.get('source_key')=='56:17'
        and event.get('id')=='9501d248-df07-4934-9ee7-9beee6b0ebf5'
        and event.get('correct_ordinal')==4
        and proof.get('method')=='authorized_source_key_correction'
        and proof.get('old_ordinal')==4 and proof.get('correct_ordinal')==1
        and proof.get('authorizing_user_request') is True and proof.get('user_personally_verified') is True
        and proof.get('key_pdf_sha256')=='40d2db5467af027c3e806db51bba9517be2e8487a8ad2d22a2bebf8c3830ccc6'
        and proof.get('official_pdf_page')==11 and proof.get('actual_official_ordinal')==1):
        require_corrected_key(question)
        return 1
    if (question.get('source_key')=='33:293'
        and event.get('id')=='58621f11-a879-4847-bfbb-b278ea264bd6'
        and event.get('correct_ordinal')==3
        and proof.get('method')=='authorized_source_key_correction'
        and proof.get('old_ordinal')==3 and proof.get('correct_ordinal')==5
        and proof.get('authorizing_user_request') is True
        and proof.get('key_pdf_sha256')=='40d2db5467af027c3e806db51bba9517be2e8487a8ad2d22a2bebf8c3830ccc6'
        and proof.get('illustration_sha256')=='5622558474d91599e53b925479a119cf7001e96ca6f8ba5718603e34ef0c2047'):
        require_corrected_key(question)
        return 5
    return event['correct_ordinal']


def require_corrected_key(question):
    expected = {**CORRECTED_KEYS,**USER_RETAINED_KEYS}.get(question.get('source_key'))
    if expected is None:
        return
    actual = [o['ordinal'] for o in question['options'] if o.get('is_correct') is True]
    if question.get('correct_ordinal') != expected or actual != [expected]:
        raise ValueError(f'Regression of authorized answer-key decision: {question.get("source_key")} requires option {expected}')
    if question.get('source_key')=='53:37' and question.get('official_key_2025_verified') is True:
        raise ValueError('53:37 has an open official PDF discrepancy; option 3 is a user decision, not an official confirmation')
