"""Start the GameCrowds stdio MCP server from a Claude Desktop extension (.mcpb) bundle.

The bundle carries the GameCrowds package in server/lib, so it needs only Python 3.10 or later and no install
step. The optional YouTube key, when the user leaves it blank, can arrive empty or as an unexpanded
${user_config.*} placeholder. Either is removed before the server starts, so GameCrowds sees it as not set.

Live report scans run from the command line, never from the extension. The live switch is removed before the
server starts, so a user-level GAMECROWDS_ENABLE_DOSSIER_LIVE (for example one set with setx on Windows) cannot turn
them on inside Claude Desktop.
"""
import os
import sys

OPTIONAL_SETTINGS = ('GAMECROWDS_YOUTUBE_API_KEY',)
DISABLED_SETTINGS = (
    'GAMECROWDS_ENABLE_DOSSIER_LIVE',
    'GAMECROWDS_ENABLE_PAID_LIVE',
    'DATAFORSEO_API_KEY',
    'DATAFORSEO_LOGIN',
    'DATAFORSEO_PASSWORD',
)


def main():
    for name in OPTIONAL_SETTINGS:
        value = os.environ.get(name)
        if value is not None and (not value.strip() or value.strip().startswith('${')):
            del os.environ[name]
    for name in DISABLED_SETTINGS:
        os.environ.pop(name, None)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib'))
    from gamecrowds import mcp_server
    return mcp_server.serve()


if __name__ == '__main__':
    sys.exit(main())
