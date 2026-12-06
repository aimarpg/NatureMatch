"""Voluntary check-in/out with the NatureMatch Android app at the RFID 2 reader.

Pure logic (protocol, iso14443, sessions, simulated) is testable without hardware.
ws1850s.py is the only module that touches I2C. See docs/checkin.md.
"""
