import os

from hypothesis import settings

settings.register_profile("ci", max_examples=50, derandomize=True, deadline=None)
settings.register_profile("extended", max_examples=500, derandomize=True, deadline=None)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "ci"))
