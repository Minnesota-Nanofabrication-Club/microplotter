"""Wiring and start-up settings of the Piezo Rev C controller on a Raspberry Pi Pico H.

Pin numbers are GPIO numbers, not physical header pins; the physical pin and
the board connector are given for each.
"""

SCK_GPIO = 18               # physical 24, J1-3
MOSI_GPIO = 19              # physical 25, J1-4
DDS_CS_GPIO = 17            # physical 22, J1-5
DAC_CS_GPIO = 20            # physical 26, J1-6
ENABLE_GPIO = 21            # physical 27, J1-7; high enables the Q1/Q2 amplifier stage
TRIGGER_INPUT_GPIO = 22     # physical 29, J1-8
TRIGGER_OUTPUT_GPIO = 16    # physical 21, J5-1; drives the trigger in loopback mode

# Both chips are write-only. GP0 is named as the unconnected SPI receive pin so
# that SPI0 does not claim GP16, which drives J5.
UNCONNECTED_MISO_GPIO = 0   # physical 1, leave unconnected
SPI_BAUDRATE_HZ = 1_000_000

DDS_MCLK_HZ = 25_000_000
MIN_FREQUENCY_HZ = 10_000
MAX_FREQUENCY_HZ = 1_000_000
START_FREQUENCY_HZ = 440_000  # bench example; the head's operating frequency must be measured

START_AMPLITUDE_PERCENT = 0.0  # percent of DAC code 0..4095, not a measured piezo voltage
DEFAULT_MODE = "loopback"      # loopback, direct or external

AMPLITUDE_SETTLE_MS = 5     # time for R3/R4/C7 to settle before the amplifier is enabled
LOOPBACK_TIMEOUT_MS = 50
POLL_INTERVAL_MS = 1
MAX_PULSE_MS = 60_000
