// Paste into the existing PRIVATE "Exam checker" Apps Script project.
// Reuses GITHUB_PAT in Script Properties; never paste your token into source.
const AF_JAN_CONFIG = Object.freeze({
  repo: 'harjotsingh5281/gpt-test',
  workflow: 'af-tcf-monitor.yml',
  timezone: 'America/Toronto',
  deadline: '2027-02-28'
});
function afJanToken_() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_PAT');
  if (!token || token.trim().length < 20) throw new Error('Missing GITHUB_PAT Script Property');
  return token.trim();
}
function afJanExpired_() {
  return Utilities.formatDate(new Date(), AF_JAN_CONFIG.timezone, 'yyyy-MM-dd') > AF_JAN_CONFIG.deadline;
}
function uninstallAfJanuaryTrigger() {
  ScriptApp.getProjectTriggers().forEach(t => {
    if (['checkAfTcf', 'checkAfJanuaryTcf'].includes(t.getHandlerFunction())) ScriptApp.deleteTrigger(t);
  });
}
function installAfJanuaryTrigger() {
  afJanToken_();
  uninstallAfJanuaryTrigger();
  if (afJanExpired_()) { Logger.log('January–February window ended.'); return; }
  ScriptApp.newTrigger('checkAfJanuaryTcf').timeBased().everyMinutes(1).create();
  Logger.log('January–February trigger installed; one-minute dispatch attempts.');
  checkAfJanuaryTcf();
}
function checkAfJanuaryTcf() {
  if (afJanExpired_()) {
    uninstallAfJanuaryTrigger();
    Logger.log('January–February window ended; trigger removed.');
    return;
  }
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const base = 'https://api.github.com/repos/' + AF_JAN_CONFIG.repo + '/actions/workflows/' + AF_JAN_CONFIG.workflow;
    const headers = {Authorization:'Bearer '+afJanToken_(), Accept:'application/vnd.github+json',
      'X-GitHub-Api-Version':'2022-11-28'};
    const runs = UrlFetchApp.fetch(base+'/runs?per_page=5',{headers, muteHttpExceptions:true});
    if (runs.getResponseCode() !== 200) throw new Error('Run lookup HTTP '+runs.getResponseCode());
    if (JSON.parse(runs.getContentText()).workflow_runs.some(r=>r.status!=='completed')) {
      Logger.log('Previous scan queued/running; skipped.'); return;
    }
    const response = UrlFetchApp.fetch(base+'/dispatches',{
      method:'post',headers,contentType:'application/json',
      payload:JSON.stringify({ref:'main',inputs:{dry_run:'false'}}),muteHttpExceptions:true
    });
    if (![200,204].includes(response.getResponseCode())) throw new Error('Dispatch HTTP '+response.getResponseCode());
    PropertiesService.getScriptProperties().setProperty('AF_JAN_LAST_ACCEPTED_UTC',new Date().toISOString());
    Logger.log('January–February dispatch accepted; confirm scan in Actions.');
  } finally { lock.releaseLock(); }
}
function afJanuaryStatus() {
  Logger.log('January trigger installed: '+ScriptApp.getProjectTriggers().some(t=>t.getHandlerFunction()==='checkAfJanuaryTcf'));
  Logger.log('Last accepted dispatch: '+(PropertiesService.getScriptProperties().getProperty('AF_JAN_LAST_ACCEPTED_UTC')||'Never'));
}
