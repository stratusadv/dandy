# Outstanding Tasks

Please make sure to check off the tasks as they are completed for tracking progress!

## v3.0.0 (Release)

### Architecture

- [x] Project Architecture Review
- [x] Cache Compatible Prompting

### Feature

- [x] MCP Support

### Design

- [x] Bots Integrity Review
- [x] Agents Integrity Review
- [x] Comment Evaluation

### Fixes

- [x] System Prompt is seemingly very bloated
- [x] Tool Descriptions or Names Not loaded into the System Prompt
- [x] Skills printing whole messages when Active VS Description of when to use
- [x] When loading a AGENTS.md we need to check the top line for a heading 1 and strip it before injecting into the system prompt.
maybe reads the size of the file first?
- [x] Thoughts output using the markdown render used in summary
- [x] `Stopping...` should have a line break at the beginning to drop to the next line
- [x] To much commenting in code which is confusing and can become stale

### Questions
- [x] what is the token for in the uri arguments for the web server? 
  - Answer: Secures again browser tabs creeping on other tabs through javascript!
