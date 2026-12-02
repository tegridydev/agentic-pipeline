"""Compatibility entry point for the three established advanced workflows."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from agentic_pipeline.template_library.advanced_runner import audit, prepare, rows, main, source_index, require, quote_check

if __name__=='__main__': raise SystemExit(main())
