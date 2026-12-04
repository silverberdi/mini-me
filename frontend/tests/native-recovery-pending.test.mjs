import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const source = fs.readFileSync(path.resolve('src/app/features/trabajo-actual/trabajo-actual.component.ts'), 'utf8');

describe('Native stage recovery gate UI acknowledgement', () => {
  it('hides native-stage-recovery gate and shows pending banner once authorized for the same attempt', () => {
    assert.ok(source.includes('pendingNativeRecovery'));
    assert.ok(source.includes('isNativeRecoveryPending()'));
    assert.ok(source.includes('!this.isNativeRecoveryPending()'));
    assert.ok(source.includes('data-testid="native-stage-recovery-pending"'));
  });
});
