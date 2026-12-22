"""Maps SEC industry codes (SIC) to broad sectors. SIC predates many modern businesses, so treat it as approximate."""


def sector_for(sic: str | None) -> str | None:
    try:
        n = int(sic or "")
    except ValueError:
        return None
    if n in (2833, 2834, 2835, 2836, 3841, 3842, 3843, 3844, 3845, 3851, 5047, 5122, 5912, 6324, 8731) or 8000 <= n < 8100: return "Healthcare"
    if n in (3570, 3571, 3572, 3575, 3576, 3577, 3578, 3661, 3663, 3669, 3670, 3672, 3674, 3677, 3678, 3679, 5045, 5065) or 7370 <= n < 7380: return "Technology"
    if n in (3711, 3713, 3714, 3715, 3716, 5010, 5013, 5500, 5531): return "Automotive"
    if 1200 <= n < 1400 or 2900 <= n < 3000 or n in (4610, 4922, 4923, 4924, 5171, 5172, 6792): return "Energy"
    if 4900 <= n < 5000: return "Utilities"
    if n == 6798 or 6500 <= n < 6600: return "Real estate"
    if 6000 <= n < 6800: return "Financials"
    if 4800 <= n < 4900 or 2700 <= n < 2800 or 7810 <= n < 7850: return "Communications and media"
    if 100 <= n < 1100 or 1400 <= n < 1500 or 2400 <= n < 2500 or 2600 <= n < 2700 or 2800 <= n < 2900 or 3200 <= n < 3400: return "Materials"
    if 2000 <= n < 2400 or 2500 <= n < 2600 or 3000 <= n < 3200 or 3630 <= n < 3660 or 3900 <= n < 4000 or 5100 <= n < 6000 or 7000 <= n < 7100 or 7900 <= n < 8000: return "Consumer"
    if 1500 <= n < 1800 or 3400 <= n < 3900 or 4000 <= n < 4800 or 5000 <= n < 5100 or 7300 <= n < 7400: return "Industrials"
    return "Other"
