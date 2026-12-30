"""
radio/ui/tables.py - The window's tables: each receiver's frequency setting and plain mode, the
Bands & Modes unit's groups and soft-key labels, the tuner's band keys.
"""
from .backend import AMReceiver, FMStereoReceiver, HFReceiver, NFMReceiver

# Each receiver remembers where it was left (the settings file keeps them), and its plain mode
FREQ_ATTR = {'AM': 'am_freq', 'FM': 'fm_freq', 'NFM': 'nfm_freq', 'HF': 'hf_freq'}
FAMILY_MODE = {'AM': 'AM', 'FM': 'FM', 'NFM': 'NFM', 'HF': 'USB'}
RX_CLASS = {'AM': AMReceiver, 'FM': FMStereoReceiver, 'NFM': NFMReceiver, 'HF': HFReceiver}
NO_MOD = ('USB', 'LSB', 'CW')                   # modes with no modulation to measure
# The Bands & Modes unit: its group keys, and the soft keys' labels where a band's own won't do
MENU_GROUPS = (('broadcast', 'Broadcast'), ('shortwave', 'Shortwave'), ('amateur', 'Amateur'),
               ('public', 'Public'), ('personal', 'Personal'), ('mode', 'Mode'))
# Soft-key labels: four characters at most, so the five cells over each key leave a space between
# neighbours (the dot matrix's 50 columns, 18 px apart at 100%)
MENU_LABEL = {'AIR': 'AIR', 'MARINE': 'MAR', 'WX': 'WX', 'PUBLIC': 'POL', 'FRS': 'FRS', 'MURS': 'MURS',
              'PMR446': 'PMR', 'CBUK': 'UKCB'}
SCA_SOFT = ((None, 'MAIN'), (67, 'SC67'), (92, 'SC92'))     # broadcast FM: what plays, the station's
                                                            # program or one on a subcarrier
MODE_SOFT = (('AM', 'AM'), ('SAM_U', 'SAMU'), ('SAM_L', 'SAML'), ('FM', 'FM'), ('NFM', 'NFM'),
             ('NFM2', 'NFMN'), ('USB', 'USB'), ('LSB', 'LSB'), ('CW', 'CW'))
MORE = 'MORE'                           # the last key of a long group's page: the next page
MODE_GLOSSARY = ('SAM: sync AM, one sideband', 'NFMN: 2.5 kHz')   # after the mode in use, on the Mode row
TUNER_BANDS = (('FM', 'FM'), ('AM', 'MW'), ('LW', 'LW'), ('SW', None))   # the tuner's band keys
