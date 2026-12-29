"""A command of fsh in a process of its own that a person has started, for the tests of what a person sees and may do. Which process is a person's is tested in
`tests/integration/test_who_asks.py`, and what only a real terminal shows with `tests/integration/terminal.py`: fsh has no setting that says who asks."""

MAIN = "from fsh.core import caller; caller.judge = lambda *_: ('person', ''); from fsh.cli import main; main()"

# The same for an installed command: `python -c AS <its file> <words>` runs that file.
AS = "import runpy, sys; from fsh.core import caller; caller.judge = lambda *_: ('person', ''); sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
