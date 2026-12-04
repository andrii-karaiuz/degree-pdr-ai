import policy from '../../shared/nickname-policy.json';

export const nicknameHint = policy.messages.format;
const invalidCharacter = new RegExp(policy.invalidCharacter);
const repeats = /(.)\1+/g;
const spam = /^(?:(.)\1{5,}|(..)\2{2,}|(...)\3{2,})$/;
const unusual = /^[b-df-hj-np-tv-xz]{7,}$/;
const collapse = (value:string) => value.replace(repeats,'$1');
const words = (values:string[]) => new Set(values.map(collapse));
const blocked = words(policy.blockedWords);
const blockedParts = words(policy.blockedParts);
const reserved = words(policy.reservedWords);
const spamWords = words(policy.spamWords);
const reviewWords = words(policy.reviewWords);
const reviewParts = words(policy.reviewParts);

export function nicknameStatus(value:string) {
  if (!value) return 'approved';
  if (value.length<policy.minLength || value.length>policy.maxLength || invalidCharacter.test(value)) return 'format';
  const folded = value.toLowerCase();
  const reduced = collapse(folded);
  if (blocked.has(reduced) || [...blockedParts].some(part=>reduced.includes(part))) return 'blocked';
  if (reserved.has(reduced)) return 'reserved';
  if (spamWords.has(reduced) || spam.test(folded)) return 'spam';
  if ([...reserved].some(word=>reduced.startsWith(word))) return 'pending';
  if (reviewWords.has(reduced) || [...reviewParts].some(part=>reduced.includes(part)) || unusual.test(folded)) return 'pending';
  return 'approved';
}

export function nicknameError(value:string) {
  const status = nicknameStatus(value);
  return status==='approved'||status==='pending' ? '' : policy.messages[status];
}
