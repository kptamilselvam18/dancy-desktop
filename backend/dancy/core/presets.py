"""Built-in popular screens: (slug, name, description, query)."""

PRESET_SCREENS = [
    ('magic-formula', 'Magic Formula',
     'High return on capital at a low earnings multiple.',
     'Return on capital employed > 25 AND Price to earning < 15 AND '
     'Market Capitalization > 500'),
    ('coffee-can', 'Coffee Can Portfolio',
     'Steady growth, high ROCE, low debt.',
     'Sales growth 3Years > 10 AND Return on capital employed > 15 AND '
     'Debt to equity < 0.5 AND Market Capitalization > 1000'),
    ('debt-free-growth', 'Debt-free growth stocks',
     'Almost no debt and strong profit growth.',
     'Debt to equity < 0.1 AND Profit growth 3Years > 20 AND '
     'Market Capitalization > 500'),
    ('high-dividend', 'High dividend yield',
     'Dividend payers with decent returns.',
     'Dividend yield > 3 AND Return on equity > 12 AND Market Capitalization > 1000'),
    ('bluechip-value', 'Undervalued bluechips',
     'Large caps at reasonable valuations.',
     'Market Capitalization > 50000 AND Price to earning < 20 AND Return on equity > 15'),
    ('low-pb', 'Below book value',
     'Profitable companies trading under book value.',
     'Price to book value < 1 AND Net profit > 0 AND Market Capitalization > 300'),
    ('momentum', 'Price momentum',
     'Strong 1-year momentum with a healthy business.',
     'Return over 1year > 40 AND Return over 3months > 10 AND Return on equity > 15'),
    ('garp', 'Growth at reasonable price',
     'PEG below 1 with good return ratios.',
     'PEG Ratio < 1 AND PEG Ratio > 0 AND Return on equity > 15 AND Debt to equity < 1'),
    ('promoter-heavy', 'High promoter holding',
     'Promoters with large skin in the game.',
     'Promoter holding > 65 AND Return on equity > 15 AND Debt to equity < 0.5'),
    ('fcf-machines', 'Free cash flow machines',
     'Strong free cash flow and high margins.',
     'Free cash flow > 500 AND OPM > 20 AND Debt to equity < 0.5'),
]
PRESETS_BY_SLUG = {p[0]: p for p in PRESET_SCREENS}
