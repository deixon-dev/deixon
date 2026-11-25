"""A lone module the package imports: its thread is package code."""
import threading


class Pump(threading.Thread):
    def run(self):
        self.pumped = True
