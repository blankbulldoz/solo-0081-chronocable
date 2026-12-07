from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / 'web'
EXAMPLE = ROOT / 'examples' / 'cutover.json'
EXAMPLES_DIR = ROOT / 'examples'
TWO_SIDE_SCENARIO = EXAMPLES_DIR / 'two-side-scenario.json'
SIDE_EXAMPLES = {
    'west': EXAMPLES_DIR / 'side-west.json',
    'east': EXAMPLES_DIR / 'side-east.json',
}
