"""Source-checkout entry point for intelligence preparation and auditing."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from agentic_pipeline.intelligence.cli import main

if __name__=='__main__':
    raise SystemExit(main())
