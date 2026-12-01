# AI-Use Disclosure

**AI assistant used:** Claude (Anthropic), through the Claude Code desktop app.

## What the AI was used for
- Writing the lab software in `lab/` from our proposal: the Mininet topology and
  router setup, the tc netem/tbf bottleneck, the iperf3 flow runner, the ss and tc
  samplers, the experiment automation (E1–E3), the analysis and plotting scripts, the
  Tahoe/Reno simulator, the packet-capture analysis script and the live demo script.
- Writing `setup_vm.sh` and adapting it to Ubuntu 24.04, and helping with VirtualBox
  setup problems.
- Drafting the documentation: `README.md`, `ARCHITECTURE.md` and
  `PROJECT_EXPLANATION.md` (an explanation of the theory and the code that we used to
  study the project).
- Help with structuring and wording the technical report.

## What we did ourselves
- The project idea, the proposal, the choice of experiments and conditions.
- Setting up the VirtualBox/Ubuntu VM and running every experiment; all measurements,
  packet captures, Wireshark screenshots and graphs come from our own runs.
- Checking the scripts' output (routing tables, traceroute, ping RTT, results) and
  interpreting the results.
- The live demonstration and the demo video.

## Difference from the proposal
Our proposal said the AI would be used in a limited way (concepts, debugging, grammar).
In practice it wrote most of the lab code and the first draft of the documentation,
as listed above. We studied the code and the explanation file so that each member can
explain the part listed under their name in the proposal.

## Verification
- `lab/selftest.py` checks the parsers, the BDP values, Jain's index and the simulator
  against the textbook figure.
- Each iperf3 run is checked to have used the requested algorithm
  (`sender_tcp_congestion` in the iperf3 JSON).
- The measured results are reported as they came out; they were not edited.
