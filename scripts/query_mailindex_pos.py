#!/usr/bin/env python3
"""Read-only PO email lookup script to run inside /opt/mailindex on Hetzner.

Usage from your local machine (Git Bash):
  ssh <your-hetzner-host> 'cd /opt/mailindex && .venv/bin/python -' < scripts/query_mailindex_pos.py > data/external/mailindex_po_matches.json
"""
import json
import sys
from datetime import datetime, timezone

from mailindex.db import connect

TARGETS = [
  {
    "local_id": 3155,
    "project_id": 1920659,
    "client": "Lionbridge",
    "start_date": "2026-05-27",
    "name": "[HO5] STMS Health / App Content Review",
    "tokens": [
      "HO5"
    ]
  },
  {
    "local_id": 3177,
    "project_id": 1921701,
    "client": "RWS Group",
    "start_date": "2026-05-22",
    "name": "251-M3119A-GMLV - HH80856 - HARM - en-US",
    "tokens": [
      "HH80856",
      "251-M3119A-GMLV"
    ]
  },
  {
    "local_id": 3178,
    "project_id": 1921702,
    "client": "RWS Group",
    "start_date": "2026-05-26",
    "name": "251-E2416A-ZELV - HH80336 - ePROD - en-US - zu-ZA",
    "tokens": [
      "HH80336",
      "251-E2416A-ZELV"
    ]
  },
  {
    "local_id": 3206,
    "project_id": 1928156,
    "client": "RWS Group",
    "start_date": "2026-06-01",
    "name": "251-J2724B-ZELV - HH84007 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH84007",
      "251-J2724B-ZELV"
    ]
  },
  {
    "local_id": 3207,
    "project_id": 1928172,
    "client": "RWS Group",
    "start_date": "2026-06-01",
    "name": "251-J2724B-ZELV - HH84018 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH84018",
      "251-J2724B-ZELV"
    ]
  },
  {
    "local_id": 3208,
    "project_id": 1928186,
    "client": "Lionbridge",
    "start_date": "2026-05-27",
    "name": "[MS STOREFRONTS]: STORE ASSISTANT  PPE REVIEW - am-ET",
    "tokens": [
      "STORE ASSISTANT"
    ]
  },
  {
    "local_id": 3209,
    "project_id": 1928192,
    "client": "RWS Group",
    "start_date": "2026-06-03",
    "name": "251-B3934A-PELV - HH85356 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH85356",
      "251-B3934A-PELV"
    ]
  },
  {
    "local_id": 3211,
    "project_id": 1932592,
    "client": "Lionbridge",
    "start_date": "2026-06-11",
    "name": "[HO6] STMS Health / App Content Review",
    "tokens": [
      "HO6"
    ]
  },
  {
    "local_id": 3220,
    "project_id": 1940946,
    "client": "Lionbridge",
    "start_date": "2026-06-22",
    "name": "LP260622-011 - [OW] Script Translation - VAMP - Shona Dialect - 0622",
    "tokens": [
      "LP260622-011"
    ]
  },
  {
    "local_id": 3221,
    "project_id": 1941846,
    "client": "RWS Group",
    "start_date": "2026-06-09",
    "name": "251-J2703B-ZELV - HH87073 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH87073",
      "251-J2703B-ZELV"
    ]
  },
  {
    "local_id": 3222,
    "project_id": 1943448,
    "client": "Sandberg Translation Partners Ltd",
    "start_date": "2026-06-12",
    "name": "Sandberg linguistic work enquiry: STP02181071.004.001",
    "tokens": [
      "STP02181071.004.001"
    ]
  },
  {
    "local_id": 3224,
    "project_id": 1944294,
    "client": "Lionbridge",
    "start_date": "2026-06-26",
    "name": "[HO7] STMS Health / App Content Review",
    "tokens": [
      "HO7"
    ]
  },
  {
    "local_id": 3225,
    "project_id": 1944310,
    "client": "RWS Group",
    "start_date": "2026-06-23",
    "name": "251-M1224A-HPRLV - HH92485 - TRLV - en-US - lg-UG",
    "tokens": [
      "HH92485",
      "251-M1224A-HPRLV"
    ]
  },
  {
    "local_id": 3226,
    "project_id": 1944311,
    "client": "RWS Group",
    "start_date": "2026-06-22",
    "name": "261-D1541A-ABVLV - HH91843 - HARM - en-US - tn-ZA",
    "tokens": [
      "HH91843",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3227,
    "project_id": 1944312,
    "client": "RWS Group",
    "start_date": "2026-06-25",
    "name": "251-J2724B-ZELV - HH93310 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH93310",
      "251-J2724B-ZELV"
    ]
  },
  {
    "local_id": 3242,
    "project_id": 1946441,
    "client": "Lionbridge",
    "start_date": "2026-06-16",
    "name": "Overwatch 2 (PVP) (LP260616-005 - [OW] Script Translation - VAMP - Shona Dialect)",
    "tokens": [
      "LP260616-005"
    ]
  },
  {
    "local_id": 3243,
    "project_id": 1946444,
    "client": "RWS Group",
    "start_date": "2026-06-23",
    "name": "251-M1224A-HPRLV - HH92485 - TRLV - en-US - lg-UG",
    "tokens": [
      "HH92485",
      "251-M1224A-HPRLV"
    ]
  },
  {
    "local_id": 3244,
    "project_id": 1946449,
    "client": "RWS Group",
    "start_date": "2026-06-29",
    "name": "251-J2703B-ZELV - HH94383 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH94383",
      "251-J2703B-ZELV"
    ]
  },
  {
    "local_id": 3252,
    "project_id": 1950114,
    "client": "Lionbridge",
    "start_date": "2026-07-06",
    "name": "[HO8] STMS Health / App Content Review",
    "tokens": [
      "HO8"
    ]
  },
  {
    "local_id": 3258,
    "project_id": 1965565,
    "client": "RWS Group",
    "start_date": "2026-07-01",
    "name": "251-J2703B-ZELV - HH95240 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HH95240",
      "251-J2703B-ZELV"
    ]
  },
  {
    "local_id": 3259,
    "project_id": 1965566,
    "client": "RWS Group",
    "start_date": "2026-06-29",
    "name": "251-M1224A-HPRLV - HH94496 - BTLV - en-US - lg-UG",
    "tokens": [
      "HH94496",
      "251-M1224A-HPRLV"
    ]
  },
  {
    "local_id": 3260,
    "project_id": 1965567,
    "client": "RWS Group",
    "start_date": "2026-07-08",
    "name": "251-G2201A-KYDLV - HH97970 - TRLV - en-US - zu-ZA",
    "tokens": [
      "HH97970",
      "251-G2201A-KYDLV"
    ]
  },
  {
    "local_id": 3261,
    "project_id": 1965568,
    "client": "RWS Group",
    "start_date": "2026-07-08",
    "name": "251-G2201A-KYDLV - HH97970 - TRLV - en-US - xh-ZA",
    "tokens": [
      "HH97970",
      "251-G2201A-KYDLV"
    ]
  },
  {
    "local_id": 3262,
    "project_id": 1965569,
    "client": "RWS Group",
    "start_date": "2026-07-09",
    "name": "251-D4252A-RCLV - HH98326 - HARM - en-US - af-ZA",
    "tokens": [
      "HH98326",
      "251-D4252A-RCLV"
    ]
  },
  {
    "local_id": 3299,
    "project_id": 1970893,
    "client": "RWS Group",
    "start_date": "2026-07-16",
    "name": "251-M1935A-ZELV - HJ10616 - IIP, RSub - en-US - af-ZA",
    "tokens": [
      "HJ10616",
      "251-M1935A-ZELV"
    ]
  },
  {
    "local_id": 3300,
    "project_id": 1970894,
    "client": "RWS Group",
    "start_date": "2026-07-16",
    "name": "251-M1935A-ZELV - HJ10793 - IIP, RSub - en-US - xh-ZA",
    "tokens": [
      "HJ10793",
      "251-M1935A-ZELV"
    ]
  },
  {
    "local_id": 3302,
    "project_id": 1970897,
    "client": "RWS Group",
    "start_date": "2026-07-16",
    "name": "251-M1935A-ZELV - HJ10793 - IIP, RSub - en-US - zu-ZA",
    "tokens": [
      "HJ10793",
      "251-M1935A-ZELV"
    ]
  },
  {
    "local_id": 3303,
    "project_id": 1970898,
    "client": "RWS Group",
    "start_date": "2026-07-20",
    "name": "251-J2724B-ZELV - HJ11492 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ11492",
      "251-J2724B-ZELV"
    ]
  },
  {
    "local_id": 3304,
    "project_id": 1970899,
    "client": "RWS Group",
    "start_date": "2026-06-24",
    "name": "261-D1541A-ABVLV - HH93093 - IIP, RSub - en-US - xh-ZA",
    "tokens": [
      "HH93093",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3305,
    "project_id": 1970900,
    "client": "RWS Group",
    "start_date": "2026-07-21",
    "name": "251-M1935A-ZELV - HJ12381 - HARM - en-US - zu-ZA",
    "tokens": [
      "HJ12381",
      "251-M1935A-ZELV"
    ]
  },
  {
    "local_id": 3306,
    "project_id": 1970902,
    "client": "RWS Group",
    "start_date": "2026-08-16",
    "name": "251-M1935A-ZELV - HJ10809 - HARM - en-US - af-ZA",
    "tokens": [
      "HJ10809",
      "251-M1935A-ZELV"
    ]
  },
  {
    "local_id": 3307,
    "project_id": 1970903,
    "client": "RWS Group",
    "start_date": "2026-08-22",
    "name": "251-G2201A-KYDLV - HJ12883 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ12883",
      "251-G2201A-KYDLV"
    ]
  },
  {
    "local_id": 3308,
    "project_id": 1970905,
    "client": "RWS Group",
    "start_date": "2026-06-23",
    "name": "261-D1541A-ABVLV - HH92718 - IIP, RSub - en-US - tn-ZA",
    "tokens": [
      "HH92718",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3309,
    "project_id": 1970906,
    "client": "RWS Group",
    "start_date": "2026-08-27",
    "name": "261-D1515A-HPRLV - HJ14209 - EDAD - en-US - tn-BW",
    "tokens": [
      "HJ14209",
      "261-D1515A-HPRLV"
    ]
  },
  {
    "local_id": 3310,
    "project_id": 1970907,
    "client": "RWS Group",
    "start_date": "2026-07-29",
    "name": "251-H3414A-ABVLV - HJ15491 - HARM - en-US - zu-ZA",
    "tokens": [
      "HJ15491",
      "251-H3414A-ABVLV"
    ]
  },
  {
    "local_id": 3312,
    "project_id": 1976643,
    "client": "Lionbridge",
    "start_date": "2026-08-03",
    "name": "PEARSON CERTIPORT EXAMS_Candidate and Admin UI_SWA",
    "tokens": [
      "CERTIPORT"
    ]
  },
  {
    "local_id": 3325,
    "project_id": 1989456,
    "client": "Lionbridge",
    "start_date": "2026-08-12",
    "name": "LP260729-019 - [OW] Doomfist's Mother's First Name",
    "tokens": [
      "LP260729-019"
    ]
  },
  {
    "local_id": 3327,
    "project_id": 1991898,
    "client": "RWS Group",
    "start_date": "2026-08-04",
    "name": "261-E3064A-PELV - HJ17658 - TRLV - en-US - xh-ZA",
    "tokens": [
      "HJ17658",
      "261-E3064A-PELV"
    ]
  },
  {
    "local_id": 3328,
    "project_id": 1991901,
    "client": "RWS Group",
    "start_date": "2026-07-29",
    "name": "251-H3414A-ABVLV - HJ15491 - HARM - en-US - zu-ZA",
    "tokens": [
      "HJ15491",
      "251-H3414A-ABVLV"
    ]
  },
  {
    "local_id": 3329,
    "project_id": 1991904,
    "client": "RWS Group",
    "start_date": "2026-08-03",
    "name": "251-C1122A-EILV - HJ17128 - ALGN, MIGR - en-US - zu-ZA",
    "tokens": [
      "HJ17128",
      "251-C1122A-EILV"
    ]
  },
  {
    "local_id": 3330,
    "project_id": 1991905,
    "client": "RWS Group",
    "start_date": "2026-08-05",
    "name": "261-E3064A-PELV - HJ17654 - TRLV - en-US - zu-ZA",
    "tokens": [
      "HJ17654",
      "261-E3064A-PELV"
    ]
  },
  {
    "local_id": 3331,
    "project_id": 1991907,
    "client": "RWS Group",
    "start_date": "2026-08-06",
    "name": "261-E3064A-PELV - HJ18555 - TRLV - en-US - af-ZA",
    "tokens": [
      "HJ18555",
      "261-E3064A-PELV"
    ]
  },
  {
    "local_id": 3332,
    "project_id": 1991909,
    "client": "RWS Group",
    "start_date": "2026-08-11",
    "name": "261-G2619A-ERTLV - HJ19947 - HARM - en-US - xh-ZA",
    "tokens": [
      "HJ19947",
      "261-G2619A-ERTLV"
    ]
  },
  {
    "local_id": 3333,
    "project_id": 1991914,
    "client": "RWS Group",
    "start_date": "2026-08-11",
    "name": "261-G2619A-ERTLV - HJ20003 - ALGN, MIGR - en-US - af-ZA",
    "tokens": [
      "HJ20003",
      "261-G2619A-ERTLV"
    ]
  },
  {
    "local_id": 3334,
    "project_id": 1991918,
    "client": "RWS Group",
    "start_date": "2026-08-14",
    "name": "261-G2619A-ERTLV - HJ21233 - ePROD - en-US - zu-ZA",
    "tokens": [
      "HJ21233",
      "261-G2619A-ERTLV"
    ]
  },
  {
    "local_id": 3335,
    "project_id": 1991922,
    "client": "RWS Group",
    "start_date": "2026-08-03",
    "name": "251-C1122A-EILV - HJ17128 - ALGN, MIGR - en-US - zu-ZA -",
    "tokens": [
      "HJ17128",
      "251-C1122A-EILV"
    ]
  },
  {
    "local_id": 3360,
    "project_id": 1998799,
    "client": "Lionbridge",
    "start_date": "2026-09-07",
    "name": "WU-018721317 - Compass Cloud/Compass Local Sept'2026",
    "tokens": [
      "WU-018721317"
    ]
  },
  {
    "local_id": 3383,
    "project_id": 2020293,
    "client": "RWS Group",
    "start_date": "2026-09-08",
    "name": "261-E3064A-PELV - HJ29291 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ29291",
      "261-E3064A-PELV"
    ]
  },
  {
    "local_id": 3384,
    "project_id": 2020297,
    "client": "RWS Group",
    "start_date": "2026-09-03",
    "name": "251-E4070A-EUQLV - HJ27701 - TRLV - en-US - om-ET",
    "tokens": [
      "HJ27701",
      "251-E4070A-EUQLV"
    ]
  },
  {
    "local_id": 3385,
    "project_id": 2020302,
    "client": "RWS Group",
    "start_date": "2026-09-02",
    "name": "261-E2635A-MMULV - HJ27371 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ27371",
      "261-E2635A-MMULV"
    ]
  },
  {
    "local_id": 3387,
    "project_id": 2022613,
    "client": "Lionbridge",
    "start_date": "2026-10-01",
    "name": "(Overwatch 2)LP260930-050 - [OW2] S06 Comic #3 Holiday - Pronunciation Guide- Job Recap",
    "tokens": [
      "LP260930-050"
    ]
  },
  {
    "local_id": 3388,
    "project_id": 2022869,
    "client": "Lionbridge",
    "start_date": "2026-10-06",
    "name": "SAMSUNG_VISUALDISPLAY- VD OSD- 3391672 / HO980",
    "tokens": [
      "HO980"
    ]
  },
  {
    "local_id": 3390,
    "project_id": 2027028,
    "client": "Lionbridge",
    "start_date": "2026-10-12",
    "name": "SAMSUNG_VISUALDISPLAY- VD OSD- 3391672 / HO981",
    "tokens": [
      "HO981"
    ]
  },
  {
    "local_id": 3391,
    "project_id": 2027918,
    "client": "Lionbridge",
    "start_date": "2026-10-07",
    "name": "[STMS] Oct 7 HO: Quality check for Samsung AI translations",
    "tokens": [
      "Samsung AI"
    ]
  },
  {
    "local_id": 3405,
    "project_id": 2043555,
    "client": "RWS Group",
    "start_date": "2026-09-29",
    "name": "261-D1515A-HPRLV - HJ36751 - pPRF - en-US - tn-BW",
    "tokens": [
      "HJ36751",
      "261-D1515A-HPRLV"
    ]
  },
  {
    "local_id": 3406,
    "project_id": 2043726,
    "client": "RWS Group",
    "start_date": "2026-10-08",
    "name": "251-H3996C-EILV - HJ39812 - HARM - en-US - af-ZA",
    "tokens": [
      "HJ39812",
      "251-H3996C-EILV"
    ]
  },
  {
    "local_id": 3407,
    "project_id": 2043727,
    "client": "RWS Group",
    "start_date": "2026-10-19",
    "name": "251-H3996C-EILV - HJ43356 - pPRF - en-US - xh-ZA",
    "tokens": [
      "HJ43356",
      "251-H3996C-EILV"
    ]
  },
  {
    "local_id": 3426,
    "project_id": 2058590,
    "client": "RWS Group",
    "start_date": "2026-11-05",
    "name": "261-D1541A-ABVLV - HJ49576 - ALGN, MIGR - en-US - xh-ZA",
    "tokens": [
      "HJ49576",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3427,
    "project_id": 2058602,
    "client": "RWS Group",
    "start_date": "2026-11-10",
    "name": "61-D1541A-ABVLV - HJ50836 - ePROD - en-US - zu-ZA",
    "tokens": [
      "HJ50836",
      "61-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3428,
    "project_id": 2058610,
    "client": "RWS Group",
    "start_date": "2026-11-11",
    "name": "251-H3414B-ABVLV - HJ52695 - pPRF - en-US - xh-ZA",
    "tokens": [
      "HJ52695",
      "251-H3414B-ABVLV"
    ]
  },
  {
    "local_id": 3429,
    "project_id": 2058613,
    "client": "RWS Group",
    "start_date": "2026-11-16",
    "name": "261-D1541A-ABVLV - HJ52860 - ePROD - en-US - tn-ZA",
    "tokens": [
      "HJ52860",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3431,
    "project_id": 2060270,
    "client": "Lionbridge",
    "start_date": "2026-11-16",
    "name": "TRANSLATION TASK - WU-019238558 - TRAVELPORT LP WU-019238558 - PRODUCTION",
    "tokens": [
      "WU-019238558"
    ]
  },
  {
    "local_id": 3439,
    "project_id": 2065778,
    "client": "Lionbridge",
    "start_date": "2026-11-20",
    "name": "[STMS] Nov 20 HO: Samsung AI Translation Evaluation (2nd Round)",
    "tokens": [
      "Samsung AI"
    ]
  },
  {
    "local_id": 3440,
    "project_id": 2065985,
    "client": "RWS Group",
    "start_date": "2026-11-10",
    "name": "261-D1541A-ABVLV - HJ50836 - ePROD - en-US - zu-ZA",
    "tokens": [
      "HJ50836",
      "261-D1541A-ABVLV"
    ]
  },
  {
    "local_id": 3441,
    "project_id": 2065989,
    "client": "RWS Group",
    "start_date": "2026-11-16",
    "name": "251-H3414B-ABVLV - HJ52695 - pPRF - en-US - xh-ZA",
    "tokens": [
      "HJ52695",
      "251-H3414B-ABVLV"
    ]
  },
  {
    "local_id": 3442,
    "project_id": 2065994,
    "client": "RWS Group",
    "start_date": "2026-11-23",
    "name": "251-H3996C-EILV - HJ55187 - HARM - en-US - af-ZA",
    "tokens": [
      "HJ55187",
      "251-H3996C-EILV"
    ]
  },
  {
    "local_id": 3443,
    "project_id": 2066022,
    "client": "RWS Group",
    "start_date": "2026-11-24",
    "name": "261-L1938A-ERTLV - HJ55955 - TRLV - en-US - zu-ZA",
    "tokens": [
      "HJ55955",
      "261-L1938A-ERTLV"
    ]
  },
  {
    "local_id": 3444,
    "project_id": 2066026,
    "client": "RWS Group",
    "start_date": "2026-11-25",
    "name": "251-H3996C-EILV - HJ56298 - TRLV - en-US - zu-ZA",
    "tokens": [
      "HJ56298",
      "251-H3996C-EILV"
    ]
  },
  {
    "local_id": 3445,
    "project_id": 2066029,
    "client": "RWS Group",
    "start_date": "2026-11-25",
    "name": "251-H3996C-EILV - HJ56298 - TRLV - en-US - xh-ZA",
    "tokens": [
      "HJ56298",
      "251-H3996C-EILV"
    ]
  },
  {
    "local_id": 3446,
    "project_id": 2066033,
    "client": "RWS Group",
    "start_date": "2026-11-25",
    "name": "51-H3996C-EILV - HJ56134 - BTLV - en-US - zu-ZA",
    "tokens": [
      "HJ56134",
      "51-H3996C-EILV"
    ]
  },
  {
    "local_id": 3447,
    "project_id": 2066036,
    "client": "RWS Group",
    "start_date": "2026-11-25",
    "name": "261-D2701A-MMULV - HJ56217 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ56217",
      "261-D2701A-MMULV"
    ]
  },
  {
    "local_id": 3448,
    "project_id": 2066040,
    "client": "RWS Group",
    "start_date": "2026-11-20",
    "name": "261-D1541A-ABVLV - HJ54526 - ePRF - en-US - xh-ZA",
    "tokens": [
      "HJ54526",
      "261-D1541A-ABVLV"
    ]
  }
]

SQL_MSG = """
SELECT m.id, m.sent_at, m.from_addr, m.from_name, m.subject,
       LEFT(coalesce(m.body_text, ''), 6000) AS body_text,
       m.has_attachments
FROM messages m
WHERE m.sent_at >= '2026-04-15'
  AND (
      m.tsv @@ websearch_to_tsquery('simple', %(q)s)
      OR m.subject ILIKE %(like)s
      OR m.body_text ILIKE %(like)s
      OR EXISTS (
          SELECT 1 FROM attachments a
          WHERE a.message_pk = m.id
            AND (a.tsv @@ websearch_to_tsquery('simple', %(q)s)
                 OR a.filename ILIKE %(like)s
                 OR a.extracted_text ILIKE %(like)s)
      )
  )
ORDER BY m.sent_at DESC
LIMIT 12
"""

SQL_ATT = """
SELECT id, filename, content_type, LEFT(coalesce(extracted_text, ''), 12000) AS extracted_text
FROM attachments
WHERE message_pk = %(mid)s
"""

def main() -> None:
    results = []
    seen_msgs = {}
    with connect() as conn:
        for idx, t in enumerate(TARGETS, 1):
            matched_ids = []
            for tok in t["tokens"]:
                rows = conn.execute(SQL_MSG, {"q": tok, "like": f"%{tok}%"}).fetchall()
                for r in rows:
                    mid = r["id"]
                    if mid not in seen_msgs:
                        atts = conn.execute(SQL_ATT, {"mid": mid}).fetchall()
                        seen_msgs[mid] = {
                            "id": mid,
                            "sent_at": r["sent_at"].isoformat() if r["sent_at"] else None,
                            "from_addr": r["from_addr"],
                            "from_name": r["from_name"],
                            "subject": r["subject"],
                            "body_text": r["body_text"],
                            "attachments": [
                                {
                                    "id": a["id"],
                                    "filename": a["filename"],
                                    "content_type": a["content_type"],
                                    "extracted_text": a["extracted_text"],
                                }
                                for a in atts
                            ],
                        }
                    if mid not in matched_ids:
                        matched_ids.append(mid)
                if matched_ids:
                    break  # primary unique token already matched
            results.append({
                "project_local_id": t["local_id"],
                "project_id": t["project_id"],
                "client": t["client"],
                "start_date": t["start_date"],
                "name": t["name"],
                "tokens": t["tokens"],
                "matched_message_ids": matched_ids,
            })
            print(f"[{idx}/{len(TARGETS)}] P{t['local_id']} ({t['tokens']}) -> {len(matched_ids)} msgs", file=sys.stderr)

    out = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "mailindex_hetzner",
        "targets_count": len(results),
        "matched_targets_count": sum(1 for r in results if r["matched_message_ids"]),
        "unique_messages_count": len(seen_msgs),
        "targets": results,
        "messages": seen_msgs,
    }
    json.dump(out, sys.stdout, indent=2)

if __name__ == "__main__":
    main()
