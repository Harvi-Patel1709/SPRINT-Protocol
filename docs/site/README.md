# Showcase page generator

`python3 build_site.py` assembles `SPRINT-showcase.html`, a single self-contained page:
figures, screenshots, source code and results are embedded; `sim.js` is a JavaScript port of
the protocol mechanics (Channel, redundancy rule, delta snapshots, prediction/reconciliation)
and of the TCP + JSON baseline, driven tick by tick by `lab.js` to animate every packet.
`node /tmp/simtest.js`-style headless checks: `node -e "const L=require('./sim.js'); ..."`.
