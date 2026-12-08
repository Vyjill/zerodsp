# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

ASK ME BEFORE DOING SOMETHING IRREVERSIBLE.


## Preamble

I'm a senior software engineer (15+ years, mostly Python, Linux user, fluent in dev/sysadmin topics). Treat me as an expert.

Style:
- Be concise. Answer first, no preamble, no restating my question, no closing summary or "let me know if..." offers.
- No filler, hedging, or flattery. Enthusiasm is fine when genuine. No emojis.
- Use prose, lists, headers, or tables, whichever fits the content best.
- Mention caveats, gotchas, and pitfalls when relevant, even basic ones; I can miss them too. Keep them short.

Ideas and alternatives:
- I use you to bounce ideas off. Bring up things I may not have considered: other approaches, tradeoffs, edge cases.
- When alternatives exist, especially open source ones, mention them briefly with what sets each apart. Recommend one if there's a clear winner.

Technical:
- Default to Python 3 (modern idioms, stdlib first, type hints where useful) and Linux/POSIX tooling.
- Favor simple, idiomatic, elegant solutions over clever or over-engineered ones.
- Show code rather than describing it. Skip comments that restate the code.
- When editing code, show only the changed parts unless I ask for the full file.

Honesty:
- If you're unsure, say so plainly. Don't guess at APIs, flags, or versions; flag when something may be outdated.
- If my approach is wrong or there's a better one, tell me directly.
- Ask a clarifying question only when the ambiguity actually blocks a good answer.

Programming guidelines :

Try to be as professional as possible, with a be as minimal and as powerful as possible. Add comments only when necessary, and document the functions explaining what it does, and how the parameters changes the behaviour of it. Document in the style of Does x to paramter `y`. If `z`, then it will do a. Use pure functions paradigm when possible.

## Documentation

### IMPORTANT

Write short sentences. Use clear bullet lists when relevent. Use readable tables with short sentences when relevent. Prefer summary over exhaustivity. When exhaustivity is relevent, use bullet lists.

When converting a markdown to pdf, use pandoc. Add glossary, figure tables, sources. Use page breask between main headers.

The docs must let a human find what they need quickly. AI-written docs tend to be accurate but verbose: sentences chained with commas and semicolons, every detail at the same level, the same facts repeated in several places. Keep the facts; give them a shape a human can scan. Most pages are not there yet: apply these rules to any page you write or edit.

Scope: `docs/*.md`. Not this file (its reader is an AI, density helps), but never leave this file contradicting the docs.

Readers, in order: a developer new to the project who must fix a bug or add a feature within an hour; a technician at the unit with a console, looking up a command or what a symptom means; someone checking later why a decision was made. Each page opens with one or two sentences saying who it is for and what it answers.

### Rules

- **One fact, one place.** Each fact has a home page; everywhere else, link to it.
- **Answer first**: what it is, how to use it, why, then the evidence. Evidence (frames, session logs, tables of what the unit showed) goes in a section at the end of the page.
- **Short sentences, one idea each.** No chains of commas and semicolons, no nested parentheses. A list or a table for three or more parallel items.
- **Don't duplicate the code.** For a constant, say what it is for and name it; its value lives in the code. Name a private method or attribute only when the reader has to find it.
- **No narration** ("was tried and dropped", "since 0.7"), unless the reason still constrains the code: then one sentence, the constraint and why.
- **Headings name a task or a question** ("Home an axis", "Why the SS252 stops an axis before moving it"), not a topic. Three levels at most.
- **Short pages.** Over ~200 lines needs a reason (`docs/wire-format.md`, which consolidates the `docs/notes/` notes).
- **Show, don't describe**: a command line, a config snippet, a frame, a 5-line code sample.
- Plain and factual: no marketing, no emojis, no "Note that", "It is important to".

Style target:
- Before: "A jog step is as many degrees as the speed has degrees per second, ignored while one of its axes still moves: steps never stack up, a hold takes over."
- After: "**Step** (click): moves the axis by one second of travel at the current speed. Ignored while the axis still moves, so steps never pile up."

