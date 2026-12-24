"""The Den — the companion's own home, a bounded place on the desktop.

Everything in this package is platform-free: actor sims, the meet-scene
director, toy physics, persistence schema and frame composition. The
single Windows surface adapter lives in `platform_win/den_window.py`;
headless tests drive the same protocol with a fake.

Design contract (user-decided):

- One individual. The desktop companion's own `Sim` is the source of
  truth. The Den never spawns a persistent second pet: when the
  companion comes home its *region* morphs to the Den rect, and the
  existing desktop overlay keeps rendering it — there is never a copy.
- The meet-scene cast (Que/Piv/Glim) are lightweight preview actors.
  Choosing one applies that *form* to the real companion as a
  config-invisible overlay (the quick-mode pattern) — reversible,
  switchable, never a rewrite of the user's profile.
- No model calls, no screen reading, no shell execution, no new input
  hooks. Cursor position only, and even that is caged while a toy
  workbench beat is running.
"""
