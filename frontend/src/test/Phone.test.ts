import { expect, it } from 'vitest';
import cases from '../../../shared/ukrainian-phone-cases.json';
import { normalizePhone } from '../phone';

it.each(cases.valid)('normalizes Ukrainian mobile number %s', (value,expected)=>{
  expect(normalizePhone(value)).toBe(expected);
});
it.each(cases.invalid)('rejects invalid or non-mobile number %s', value=>{
  expect(()=>normalizePhone(value)).toThrow();
});
it('allows an empty contact draft but requires a number for SMS',()=>{
  expect(normalizePhone('',true)).toBe('');
  expect(()=>normalizePhone('')).toThrow('Введіть мобільний номер');
});
