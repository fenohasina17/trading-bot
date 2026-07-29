"""
Logique partagée de la stratégie M5 Opening Range Break + Confluence Multi-Indicateurs.
Utilisé à la fois par backtest.py (simulation historique) et live_trading.py (exécution
en temps réel via MetaTrader 5), pour garantir que les deux tournent avec exactement
les mêmes règles.
"""

import numpy as np
import pandas as pd
from datetime import time

# ============================================================
# PARAMÈTRES DE LA STRATÉGIE
# ============================================================
NY_OPEN = time(8, 0)     # 8:00 AM EST
NY_CLOSE = time(11, 0)   # 11:00 AM EST
DAY_CLOSE = time(23, 55) # 23:55 EST
RISK_REWARD_RATIO = 1.5  # RR 1:1.5
MAX_DAILY_TRADES = 5

# ============================================================
# INDICATEURS TECHNIQUES & FILTRE DE CONFLUENCE
# ============================================================
# Chaque indicateur "vote" pour ou contre le signal de breakout.
# On n'entre en position que si assez d'indicateurs sont d'accord,
# ce qui élimine une bonne partie des faux breakouts.

INDICATORS_ENABLED = {
    'ema_trend':      True,   # Tendance long terme (Close vs EMA 200)
    'ema_cross':      True,   # Croisement EMA rapide/lente (20/50)
    'rsi':            True,   # Momentum (RSI 14)
    'macd':           True,   # Momentum/tendance (MACD 12/26/9)
    'adx':            True,   # Force de la tendance (ADX 14 + DI)
    'vwap':           True,   # Biais de session (VWAP journalier)
    'volume':         True,   # Participation (TICKVOL vs sa moyenne)
    'stochastic':     True,   # Momentum court terme (Stochastique 14/3)
    'bollinger':      True,   # Position par rapport à la bande médiane
    'atr_volatility': True,   # Volatilité en expansion (ATR vs sa moyenne)
}

MIN_CONFLUENCE_SCORE = 5   # Nombre mini d'indicateurs favorables pour trader (sur 10 max)
ADX_TREND_THRESHOLD = 20   # ADX > 20 = marché qui tend (évite les phases sans direction)
RSI_OVERBOUGHT = 75
RSI_OVERSOLD = 25
ATR_PERIOD = 14


def add_indicators(df):
    """Calcule tous les indicateurs techniques utilisés par le filtre de confluence"""
    close, high, low = df['CLOSE'], df['HIGH'], df['LOW']

    # --- Moyennes mobiles exponentielles (tendance) ---
    df['EMA_FAST'] = close.ewm(span=20, adjust=False).mean()
    df['EMA_SLOW'] = close.ewm(span=50, adjust=False).mean()
    df['EMA_TREND'] = close.ewm(span=200, adjust=False).mean()

    # --- RSI (momentum) ---
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    df['RSI'] = (100 - (100 / (1 + rs))).fillna(50)

    # --- MACD (momentum/tendance) ---
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    df['MACD'] = ema12 - ema26
    df['MACD_SIGNAL'] = df['MACD'].ewm(span=9, adjust=False).mean()
    df['MACD_HIST'] = df['MACD'] - df['MACD_SIGNAL']

    # --- ATR (volatilité, sert aussi à l'ADX) ---
    prev_close = close.shift()
    true_range = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs()
    ], axis=1).max(axis=1)
    df['ATR'] = true_range.ewm(alpha=1 / ATR_PERIOD, adjust=False).mean()
    df['ATR_MA'] = df['ATR'].rolling(50).mean()

    # --- ADX / +DI / -DI (force de la tendance) ---
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)
    plus_dm_smooth = plus_dm.ewm(alpha=1 / ATR_PERIOD, adjust=False).mean()
    minus_dm_smooth = minus_dm.ewm(alpha=1 / ATR_PERIOD, adjust=False).mean()
    df['PLUS_DI'] = 100 * (plus_dm_smooth / df['ATR'].replace(0, np.nan))
    df['MINUS_DI'] = 100 * (minus_dm_smooth / df['ATR'].replace(0, np.nan))
    dx = 100 * (df['PLUS_DI'] - df['MINUS_DI']).abs() / (df['PLUS_DI'] + df['MINUS_DI']).replace(0, np.nan)
    df['ADX'] = dx.ewm(alpha=1 / ATR_PERIOD, adjust=False).mean()

    # --- Bandes de Bollinger (volatilité) ---
    df['BB_MID'] = close.rolling(20).mean()
    bb_std = close.rolling(20).std()
    df['BB_UPPER'] = df['BB_MID'] + 2 * bb_std
    df['BB_LOWER'] = df['BB_MID'] - 2 * bb_std

    # --- Stochastique (momentum court terme) ---
    low_min = low.rolling(14).min()
    high_max = high.rolling(14).max()
    df['STOCH_K'] = 100 * (close - low_min) / (high_max - low_min).replace(0, np.nan)
    df['STOCH_D'] = df['STOCH_K'].rolling(3).mean()

    # --- VWAP journalier (biais de session, se réinitialise chaque jour) ---
    typical_price = (high + low + close) / 3
    tpv = typical_price * df['TICKVOL']
    day = df['DATETIME'].dt.date
    df['VWAP'] = tpv.groupby(day).cumsum() / df['TICKVOL'].groupby(day).cumsum().replace(0, np.nan)

    # --- Volume moyen (participation) ---
    df['VOL_MA'] = df['TICKVOL'].rolling(20).mean()

    return df


def calculate_opening_range(df_day):
    """Calcule l'Opening Range pour un jour donné (première bougie M5 après 8:00 EST)"""
    if len(df_day) == 0:
        return None, None, None

    morning_data = df_day[
        (df_day['TIME_EST'].dt.time >= NY_OPEN)
    ].head(1)  # Seulement la première bougie

    if len(morning_data) == 0:
        return None, None, None

    or_high = morning_data['HIGH'].iloc[0]
    or_low = morning_data['LOW'].iloc[0]
    or_size = or_high - or_low

    return or_high, or_low, or_size


def evaluate_confluence(row, direction):
    """
    Évalue combien d'indicateurs confirment un signal BUY/SELL.
    Retourne (score, score_max, détails) pour filtrer les faux breakouts.
    Les valeurs NaN (période de warm-up des indicateurs) sont automatiquement
    défavorables, donc aucun trade n'est pris tant que les indicateurs
    n'ont pas assez d'historique.
    """
    checks = {}

    if INDICATORS_ENABLED['ema_trend']:
        checks['ema_trend'] = (row['CLOSE'] > row['EMA_TREND']) if direction == 'BUY' else (row['CLOSE'] < row['EMA_TREND'])

    if INDICATORS_ENABLED['ema_cross']:
        checks['ema_cross'] = (row['EMA_FAST'] > row['EMA_SLOW']) if direction == 'BUY' else (row['EMA_FAST'] < row['EMA_SLOW'])

    if INDICATORS_ENABLED['rsi']:
        checks['rsi'] = (50 < row['RSI'] < RSI_OVERBOUGHT) if direction == 'BUY' else (RSI_OVERSOLD < row['RSI'] < 50)

    if INDICATORS_ENABLED['macd']:
        checks['macd'] = (row['MACD_HIST'] > 0) if direction == 'BUY' else (row['MACD_HIST'] < 0)

    if INDICATORS_ENABLED['adx']:
        if direction == 'BUY':
            checks['adx'] = (row['ADX'] > ADX_TREND_THRESHOLD) and (row['PLUS_DI'] > row['MINUS_DI'])
        else:
            checks['adx'] = (row['ADX'] > ADX_TREND_THRESHOLD) and (row['MINUS_DI'] > row['PLUS_DI'])

    if INDICATORS_ENABLED['vwap']:
        checks['vwap'] = (row['CLOSE'] > row['VWAP']) if direction == 'BUY' else (row['CLOSE'] < row['VWAP'])

    if INDICATORS_ENABLED['volume']:
        checks['volume'] = row['TICKVOL'] > row['VOL_MA']

    if INDICATORS_ENABLED['stochastic']:
        if direction == 'BUY':
            checks['stochastic'] = (row['STOCH_K'] > row['STOCH_D']) and (row['STOCH_K'] < 80)
        else:
            checks['stochastic'] = (row['STOCH_K'] < row['STOCH_D']) and (row['STOCH_K'] > 20)

    if INDICATORS_ENABLED['bollinger']:
        checks['bollinger'] = (row['CLOSE'] > row['BB_MID']) if direction == 'BUY' else (row['CLOSE'] < row['BB_MID'])

    if INDICATORS_ENABLED['atr_volatility']:
        checks['atr_volatility'] = row['ATR'] > row['ATR_MA']

    score = sum(1 for v in checks.values() if v)
    max_score = len(checks)
    return score, max_score, checks
