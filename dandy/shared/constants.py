__VERSION__ = '3.0.0a10'


SQLITE_CACHE_TABLE_NAME = 'cache'
SQLITE_CACHE_DB_NAME = 'cache.db'
CACHE_DEFAULT_NAME: str = 'dandy'
CACHE_KEY_HASH_LAYER_LIMIT = (
    3  # This should be set to 3 as anything higher will pull in unwanted attributes for caching.
)


RECORDING_OUTPUT_DIRECTORY = 'recordings'
RECORDING_DEFAULT_NAME = 'default'
RECORDING_POSTFIX_NAME = '_recording'


DEFAULT_SETTINGS_MODULE = 'dandy_settings'

DANDY_JSON_FILE_NAME = 'dandy.json'
DANDY_HOME_CONFIG_DIRECTORY_NAME = 'dandy'
DANDY_LOCAL_DIRECTORY_NAME = f'.{DANDY_HOME_CONFIG_DIRECTORY_NAME}'


HTTP_RETRY_BACKOFF_MAX_SECONDS = 30


# How many extra attempts a completion that came back with neither text nor a tool
# call gets before the request gives up. An empty reply is a provider hiccup rather
# than a formatting mistake, so it is retried apart from the validation budget.
EMPTY_COMPLETION_RETRY_COUNT = 2


CLI_WORKING_DIRECTORY = 'cli'
WEBVIEW_HTML_FILE_NAME = 'dandy.html'
LOGS_DIRECTORY_NAME = 'logs'

DOUBLE_ESCAPE_WINDOW_SECONDS = 1.0


AGENT_WORKING_DIRECTORY = 'agent'
SESSIONS_DIRECTORY_NAME = 'sessions'
SKILLS_DIRECTORY_NAME = 'skills'
AGENTS_MD_FILE_NAME = 'AGENTS.md'
SKILL_FILE_NAME = 'SKILL.md'
ATTACHMENTS_DIRECTORY_NAME = 'attachments'


BROWSER_DIRECTORY_NAME = 'browser'
BROWSER_SCREENSHOTS_DIRECTORY_NAME = 'screenshots'

BROWSER_IDLE_TIMEOUT_SECONDS = 300

BROWSER_CONNECT_TIMEOUT_SECONDS = 20

BROWSER_PAGE_LOAD_TIMEOUT_SECONDS = 30

BROWSER_COMMAND_TIMEOUT_SECONDS = 15


WEB_FETCH_MAX_BYTES = 2_000_000


# Project artifacts the CLI writes every turn or on every failure. Nothing ever
# deleted them, so a project driven for weeks accumulated every attachment copy,
# browser profile, screenshot, and flight dump it ever produced.
ARTIFACT_MAX_AGE_DAYS = 14
FLIGHT_DUMP_FILE_LIMIT = 20

# Background job logs live in the shared temp directory, where one killed
# process cannot reap another's leftovers.
JOB_LOG_MAX_AGE_HOURS = 24
