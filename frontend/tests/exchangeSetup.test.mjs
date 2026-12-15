import test from 'node:test';
import assert from 'node:assert/strict';
import { exchangeSetup } from '../utils/exchangeSetup.ts';

const valid = {
  clientId: 'a0b1c2d3-1111-2222-3333-abcdef012345',
  principalId: 'd3c2b1a0-4444-5555-6666-fedcba543210',
  address: 'rechnungen@verein.example',
  controlAddress: 'anderes-postfach@verein.example',
};

test('missing or confused identities never produce executable setup commands', () => {
  for (const field of Object.keys(valid)) {
    for (const value of ['', 'invalid', '00000000-0000-0000-0000-000000000000']) {
      const result = exchangeSetup({ ...valid, [field]: value });
      assert.ok(result.errors.length, `${field}: ${value}`);
      assert.equal(result.setup, '');
      assert.equal(result.verify, '');
    }
  }
  assert.ok(exchangeSetup({ ...valid, principalId: valid.clientId }).errors.length);
  assert.ok(exchangeSetup({ ...valid, controlAddress: ' RECHNUNGEN@VEREIN.EXAMPLE ' }).errors.length);
});

test('PowerShell, OPATH, wildcard, newline and Unicode injections cannot enter generated commands', () => {
  const payloads = [
    "x'; Remove-Item *; #'@verein.example", '$(Get-Secret)@verein.example',
    'x`nWrite-Output@verein.example', 'x@verein.example\nWrite-Output PWN',
    "x' -or Alias -like '*'@verein.example", '*@verein.example',
    'x@verein.example;Write-Output PWN', 'x@verein.example\u202e',
    'x\u0000@verein.example', 'x@verein.example\r\n;Write-Output PWN',
    'x@verein.example\t;Write-Output PWN', 'x@verein.example"',
    'x@-verein.example', 'x@verein..example', 'a'.repeat(65) + '@verein.example',
  ];
  for (const field of Object.keys(valid)) {
    for (const value of payloads) {
      const result = exchangeSetup({ ...valid, [field]: value });
      assert.ok(result.errors.length, `${field}: ${JSON.stringify(value)}`);
      assert.equal(result.setup, '');
      assert.equal(result.verify, '');
    }
  }
});

test('commands scope both roles to a stable single-mailbox ID and test an excluded mailbox', () => {
  const result = exchangeSetup({ ...valid, clientId: ' ' + valid.clientId.toUpperCase() + ' ', address: ' Rechnung+test@verein.example ' });
  assert.deepEqual(result.errors, []);
  assert.match(result.setup, /\$mailbox = 'rechnung\+test@verein\.example'/);
  assert.match(result.setup, /ExternalDirectoryObjectId -eq '\$mailboxId'/);
  assert.match(result.setup, /\$recipients.Count -ne 1/);
  assert.match(result.setup, /\$mailboxId -eq \$controlId/); // Alias guard, in addition to UI address comparison.
  assert.match(result.setup, /\$ErrorActionPreference = 'Stop'/);
  const grants = result.setup.split('\n').filter(line => line.includes('New-ManagementRoleAssignment'));
  assert.equal(grants.length, 2);
  for (const line of grants) assert.match(line, /-App \$principalId -CustomResourceScope \$scopeName/);
  assert.ok(grants.some(line => line.includes("'Application Mail.ReadWrite'")));
  assert.ok(grants.some(line => line.includes("'Application Mail.Send'")));
  assert.match(result.verify, /-Resource \$mailbox/);
  assert.match(result.verify, /-Resource \$controlMailbox/);
  assert.match(result.verify, /\$mailboxId -eq \$controlId/);
  assert.doesNotMatch(result.verify, /New-|Set-|Remove-/);
  assert.doesNotMatch(result.setup + result.verify, /ClientSecret|client_secret|Grant-Mg|Invoke-Expression|Set-ExecutionPolicy|SkipCertificate/);
});
