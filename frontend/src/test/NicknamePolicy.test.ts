import { expect, it } from 'vitest';
import cases from '../../../shared/nickname-policy-cases.json';
import { nicknameError, nicknameHint, nicknameStatus } from '../nicknamePolicy';

it('uses the same nickname cases as the API',()=>{
  for (const [status,values] of Object.entries(cases)) {
    for (const value of values) expect(nicknameStatus(value),JSON.stringify(value)).toBe(status);
  }
  expect(nicknameError('Abc')).toBe(nicknameHint);
  expect(nicknameError('BlyatDriver')).toBe('');
});
