# Overview
This is yonder, a graphical tool for editing Wwise soundbanks specifically for Fromsoft games starting from Elden Ring. The main goal is to provide tools and workflows that simplify common complex edits, like adding boss music themes and typical sound structures. It is not meant to be a complete replacement for Wwise, although it offers many similar functionalities.

# Style
- Above all, the code must remain human readable and maintainable: that means clear, concise, well written, not verbose. Practicality should never be sacrified just to follow good coding practices.
- Maintain existing code and documentation style conventions
- Use `ruff` for formatting code
- New functions and workflows should be covered by tests
- New user-facing tools should be covered in the [docs/](docs/)
- Changes to [docs/](docs/) should be sparse, meaningful, and must be reviewed by me before committing

# Conventions
- The tool will typically compiled and distributed for windows, but Linux compatibility is desired even though some of the external tools (dlls, wwise exe) may not be available there
- Avoid em-dashes, unicode arrows and similar non-standard characters
- Add short comments where code addresses specific pitfalls
- Always document the purpose of any mathematical or audio calculation that goes beyond basic operations
- Never add comments describing how some previous iteration of the code had failed
- Inner functions are preferrable for e.g. callback wrappers that are only needed by a single function
