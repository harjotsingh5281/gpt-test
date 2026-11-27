// Paste into the existing PRIVATE "Exam checker" Apps Script project.
// Reuse its GITHUB_PAT Script Property. Never put a token in this file.
const AF_CONFIG = Object.freeze({
  repo: 'harjotsingh5281/gpt-test',
  workflow: 'af-tcf-monitor.yml',
  timezone: 'America/Toronto',
  deadline: '2026-11-30'
});
function installAfTrigger() {
  afToken_();
  // Retire the old TCF triggers in this project only.
  const names = ['checkAfTcf', 'checkDecemberTcf', 'maybeCheckDecemberTcf', 'checkJanuaryTcf'];
  ScriptApp.getProjectTriggers().forEach(t => {
    if (names.includes(t.getHandlerFunction())) ScriptApp.deleteTrigger(t);
  });
  if (afExpired_()) {
    Logger.log('Registration deadline passed; no trigger installed.');
    return;
  }
  ScriptApp.newTrigger('checkAfTcf').timeBased().everyMinutes(1).create();
  Logger.log('AF one-minute trigger installed.');
  checkAfTcf();
}
function afExpired_() {
  return Utilities.formatDate(new Date(), AF_CONFIG.timezone, 'yyyy-MM-dd') > AF_CONFIG.deadline;
}
function afToken_() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_PAT');
  if (!token || token.trim().length < 20) throw new Error('Set GITHUB_PAT in Script Properties.');
  return token.trim();
}
function checkAfTcf() {
  if (afExpired_()) {
    uninstallAfTrigger();
    Logger.log('Registration window ended; AF trigger removed.');
    return;
  }
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) { Logger.log('Another dispatch is running.'); return; }
  try {
    const base = 'https://api.github.com/repos/' + AF_CONFIG.repo + '/actions/workflows/' + AF_CONFIG.workflow;
    const headers = {
      Authorization: 'Bearer ' + afToken_(),
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28'
    };
    // Do not build a queue or interrupt a scan if GitHub is taking longer than a minute.
    const runs = UrlFetchApp.fetch(base + '/runs?per_page=5', {headers, muteHttpExceptions: true});
    if (runs.getResponseCode() !== 200) throw new Error('GitHub run lookup HTTP ' + runs.getResponseCode());
    if (JSON.parse(runs.getContentText()).workflow_runs.some(r => r.status !== 'completed')) {
      Logger.log('AF scan already queued/running; skipped this tick.');
      return;
    }
    const result = UrlFetchApp.fetch(base + '/dispatches', {
      method: 'post', headers, contentType: 'application/json',
      payload: JSON.stringify({ref: 'main', inputs: {dry_run: 'false'}}),
      muteHttpExceptions: true
    });
    if (![200, 204].includes(result.getResponseCode())) throw new Error('AF dispatch HTTP ' + result.getResponseCode());
    PropertiesService.getScriptProperties().setProperty('AF_LAST_ACCEPTED_UTC', new Date().toISOString());
    Logger.log('AF dispatch accepted. Verify actual scan in GitHub Actions.');
  } finally {
    lock.releaseLock();
  }
}
function uninstallAfTrigger() {
  ScriptApp.getProjectTriggers().forEach(t => {
    if (t.getHandlerFunction() === 'checkAfTcf') ScriptApp.deleteTrigger(t);
  });
  Logger.log('AF trigger removed.');
}
function afStatus() {
  Logger.log('AF trigger installed: ' + ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === 'checkAfTcf'));
  Logger.log('Last accepted AF dispatch: ' + (PropertiesService.getScriptProperties().getProperty('AF_LAST_ACCEPTED_UTC') || 'Never'));
}
