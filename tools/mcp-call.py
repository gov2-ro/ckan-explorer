"""Calls one tool of the MCP endpoint of api.py and prints the answer as JSON.

Usage (needs the `mcp` package):
  python tools/mcp-call.py [--url URL] TOOL 'JSON_ARGS'
  python tools/mcp-call.py [--url URL] --list           # server instructions, then tool names, descriptions and argument schemas
  python tools/mcp-call.py --instructions               # the server instructions
The default URL is http://127.0.0.1:8011/mcp. Exit code 1 when the tool refuses or fails.
"""
import argparse, asyncio, json, sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def run(url, tool, args, list_tools, instructions):
    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            if instructions:
                print(init.instructions)
                return 0
            if list_tools:
                print('SERVER INSTRUCTIONS\n' + (init.instructions or '') + '\n\nTOOLS')
                tools = await session.list_tools()
                print(json.dumps([{'name': t.name, 'description': t.description, 'inputSchema': t.inputSchema} for t in tools.tools], ensure_ascii=False, indent=2))
                return 0
            res = await session.call_tool(tool, args)
            text = res.content[0].text if res.content else ''
            try:
                data = json.loads(text)
            except ValueError:
                data = {'error': text}
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 1 if res.isError or (isinstance(data, dict) and (data.get('refused') or 'error' in data)) else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--url', default='http://127.0.0.1:8011/mcp')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--instructions', action='store_true')
    ap.add_argument('tool', nargs='?')
    ap.add_argument('args', nargs='?', default='{}')
    a = ap.parse_args()
    if not (a.list or a.instructions or a.tool):
        ap.error('give a TOOL, or --list')
    try:
        args = json.loads(a.args)
    except ValueError as e:
        ap.error('JSON_ARGS is not valid JSON: %s' % e)
    sys.exit(asyncio.run(run(a.url, a.tool, args, a.list, a.instructions)))


if __name__ == '__main__':
    main()
