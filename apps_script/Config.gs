/**
 * Settings live in Script Properties (Project Settings > Script properties).
 * You type these yourself:
 *   TELEGRAM_BOT_TOKEN   from BotFather
 *   GITHUB_TOKEN         fine-grained token, only this repo, "Actions: Read and write"
 *   GITHUB_REPO          owner/name, e.g. ahmed/route-lectures-tool
 *   WEBAPP_URL           the /exec link you get after "Deploy > New deployment"
 *   MATERIALS_FOLDER     optional: link or id of Materials_C10 (else found by name)
 * setupAll() creates these for you (never share them):
 *   PIPELINE_SECRET, TG_PATH_SECRET, PAIR_CODE
 */
const CFG = {
  MATERIALS_NAME: 'Materials_C10',
  RESULTS_NAME: 'Route_Lectures_Results',
  SHEET_NAME: 'Route Lectures Map',
  STATE_FILE: 'state.json',
  WORKFLOW: 'analyze.yml',
  WATCH_WORKFLOW: 'watch.yml',
  BRANCH: 'main',
  STABLE_MINUTES: 20,        // video size must stay the same this long before it counts as uploaded
  MAX_DEPTH: 4,              // how many folder levels under an engineer are searched for lessons
  STUCK_HOURS: 7,            // a job with no answer after this is reported as stuck
  MATCH_MIN: 0.25,           // minimum similarity to suggest a matching lesson
  TOPIC_MIN: 0.18,           // minimum similarity for "compare on a topic"
  MAX_BUTTON_TEXT: 60,
};

function prop_(key) {
  return PropertiesService.getScriptProperties().getProperty(key) || '';
}

function setProp_(key, value) {
  PropertiesService.getScriptProperties().setProperty(key, String(value));
}
