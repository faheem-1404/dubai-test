import os, unittest, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['PLOTLINE_TEST_FIXTURES']='1'
suite=unittest.defaultTestLoader.discover('tests')
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
