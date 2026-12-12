from setuptools import setup

setup(name="example-engine",
      entry_points={"console_scripts": ["example-tool=deixon_engine.tool:main"]})
