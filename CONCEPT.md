# Possible use case

Htmx sse chat interface, support openai API, Codex node package as a back end, Gemini, generic openai adapter for vllm or similar

# Dir browser to set agent to project path

Upload markdown specs to chat, transfer to working dir, to pass to codex for actioning

Stream back fs changes, f list, open remote file, edit / save / push

# Two agents

Dev/PM, each with their own chat window, each should support its own mcp connections and well as shared mcp connections between dev/pm

the dev agent running in project path, runs codex session in remote project dir, stream responses back to chat, stream back transcript view, expose "/" commands to UI chat
project manager, runs server side, sees all project chats, can upload markdown specs from UI to PM agent for actioning on specific projects we have agents running in, the PM can respond in agent chats, read results, and iterate until tasks are completed
Req

# global mcp connections

per agent mcp connections
expose as mcp to other systems
expose server host git dir paths to UI
expose sshfs git dir mounts to UI
need to configure ssh pub key and ssh conn details for sshfs connections in UI
must have responsive layout and transition well to mobile
for desktop, should show tabbed chats or side by side dev/pm chat panes
project chats and git dir browser in left side pane of desktop view
include header/footer with horiz dividers and relevant header links / buttons / elements / etc
