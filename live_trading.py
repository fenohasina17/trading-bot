"""
Bot de trading en temps réel - XAUUSD M5 Opening Range Break + Confluence Multi-Indicateurs
Exécution via MetaTrader 5 (compte DÉMO par défaut).

⚠️ IMPORTANT - ENVIRONNEMENT REQUIS
Le package Python `MetaTrader5` ne fonctionne QUE sous Windows, et seulement si le
terminal MT5 (terminal64.exe) tourne sur la MÊME machine que ce script. Comme tu es
sur macOS via Wine/Parallels/Boot Camp, ce script doit être lancé DANS cet environnement
Windows (le même Python qui a accès au terminal MT5), pas depuis le Python natif macOS.

INSTALLATION (dans l'environnement Windows) :
    pip install MetaTrader5 pandas numpy

AVANT DE LANCER :
1. Ouvre MetaTrader 5, connecte-toi à ton compte DÉMO, active "Algo Trading".
2. Ajoute XAUUSD au Market Watch si ce n'est pas déjà fait.
3. Vérifie/ajuste SERVER_TO_EST_OFFSET_HOURS ci-dessous (voir explication plus bas) —
   c'est le point le plus important à corriger avant de lancer, sinon les horaires de
   session (8h-11h EST) seront décalés par rapport à l'heure réelle de New York.
4. Laisse SEND_ORDERS = False pour un premier test "à blanc" (dry run) qui affiche les
   signaux sans envoyer d'ordre, avant de passer à True.

Le bot refuse de trader si le compte connecté n'est pas un compte démo (garde-fou de
sécurité), sauf si tu modifies explicitement ALLOW_REAL_ACCOUNT.
"""

import time as time_module
import pandas as pd

try:
    import MetaTrader5 as mt5
except ImportError:
    raise SystemExit(
        "❌ Le package 'MetaTrader5' n'est pas installé, ou tu exécutes ce script dans "
        "un Python qui n'a pas accès au terminal MT5 (macOS natif par exemple).\n"
        "   -> Lance ce script depuis le Python de ton environnement Windows "
        "(Parallels/Boot Camp/Wine) où MT5 est installé, avec : pip install MetaTrader5"
    )

from strategy import (
    NY_OPEN, NY_CLOSE, DAY_CLOSE, RISK_REWARD_RATIO, MAX_DAILY_TRADES,
    INDICATORS_ENABLED, MIN_CONFLUENCE_SCORE,
    add_indicators, calculate_opening_range, evaluate_confluence,
)

# ============================================================
# CONFIGURATION - À VÉRIFIER AVANT DE LANCER
# ============================================================
SYMBOL = "XAUUSD"
MAGIC_NUMBER = 20260728          # identifiant unique des ordres placés par ce bot
RISK_PERCENT = 0.02              # 2% du solde du compte, risqué par trade
ALLOW_REAL_ACCOUNT = False       # garde-fou : reste à False tant que tu n'as pas validé en démo
SEND_ORDERS = False              # False = dry run (affiche les signaux, n'envoie aucun ordre)
POLL_SECONDS = 5                 # fréquence de vérification d'une nouvelle bougie M5
WARMUP_BARS = 1000               # bougies M5 chargées au démarrage pour les indicateurs (EMA200 etc.)
ORDER_DEVIATION = 20             # slippage max toléré, en points

# Décalage entre l'heure du serveur MT5 et l'heure de New York (EST/EDT).
# ⚠️ À VÉRIFIER TOI-MÊME avant de lancer : compare l'horloge du terminal MT5
# (en bas à droite du logiciel) à l'heure réelle de New York.
#   SERVER_TO_EST_OFFSET_HOURS = heure_NY - heure_serveur_MT5
# Exemple : si le serveur MT5 affiche 15:00 quand il est 8:00 à New York -> -7.
# Beaucoup de brokers utilisent GMT+2/+3 en hiver et GMT+3 en été : à recalculer
# après chaque changement d'heure (Europe/US ne changent pas aux mêmes dates).
SERVER_TO_EST_OFFSET_HOURS = -7


def connect():
    if not mt5.initialize():
        raise RuntimeError(f"❌ Échec de connexion à MT5: {mt5.last_error()}")

    account = mt5.account_info()
    if account is None:
        mt5.shutdown()
        raise RuntimeError("❌ Impossible de récupérer les infos du compte")

    print(f"✅ Connecté: compte {account.login} ({account.server}) — {account.currency} {account.balance:,.2f}")

    if account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO and not ALLOW_REAL_ACCOUNT:
        mt5.shutdown()
        raise RuntimeError(
            "🛑 Ce compte n'est PAS un compte démo. Par sécurité, le bot refuse de trader.\n"
            "   Si tu veux vraiment trader en réel, passe ALLOW_REAL_ACCOUNT = True en "
            "connaissance de cause (et vérifie d'abord des jours de fonctionnement en démo)."
        )

    if not mt5.symbol_select(SYMBOL, True):
        mt5.shutdown()
        raise RuntimeError(f"❌ Symbole {SYMBOL} introuvable ou non activable dans Market Watch")

    return account


def fetch_bars(n=WARMUP_BARS):
    rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M5, 0, n)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"❌ Impossible de récupérer les bougies: {mt5.last_error()}")

    df = pd.DataFrame(rates)
    df['DATETIME'] = pd.to_datetime(df['time'], unit='s')
    df = df.rename(columns={
        'open': 'OPEN', 'high': 'HIGH', 'low': 'LOW', 'close': 'CLOSE',
        'tick_volume': 'TICKVOL', 'real_volume': 'VOL', 'spread': 'SPREAD',
    })
    df['TIME_EST'] = df['DATETIME'] + pd.Timedelta(hours=SERVER_TO_EST_OFFSET_HOURS)
    df = add_indicators(df)
    return df


def calculate_lot_size(stop_distance, risk_amount):
    """Taille de position calculée à partir des specs réelles du broker (tick value/size),
    plus précis que l'approximation utilisée dans le backtest."""
    info = mt5.symbol_info(SYMBOL)
    if info is None or stop_distance <= 0:
        return 0.0

    ticks = stop_distance / info.trade_tick_size
    loss_per_lot = ticks * info.trade_tick_value
    if loss_per_lot <= 0:
        return 0.0

    lot = risk_amount / loss_per_lot
    lot = max(info.volume_min, min(info.volume_max, lot))
    step = info.volume_step
    lot = round(lot / step) * step
    return round(lot, 2)


def send_market_order(direction, lot, sl, tp, comment):
    tick = mt5.symbol_info_tick(SYMBOL)
    price = tick.ask if direction == 'BUY' else tick.bid
    order_type = mt5.ORDER_TYPE_BUY if direction == 'BUY' else mt5.ORDER_TYPE_SELL

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": lot,
        "type": order_type,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": ORDER_DEVIATION,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    if not SEND_ORDERS:
        print(f"🧪 [DRY RUN] Ordre {direction} {lot} lots @ {price:.3f} SL={sl:.3f} TP={tp:.3f} — non envoyé")
        return True

    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"❌ Échec de l'ordre: {result.retcode if result else mt5.last_error()} - {getattr(result, 'comment', '')}")
        return False

    print(f"✅ Ordre exécuté: {direction} {lot} lots @ {result.price:.3f} (ticket {result.order})")
    return True


def close_position(position, reason):
    tick = mt5.symbol_info_tick(SYMBOL)
    direction = 'SELL' if position.type == mt5.ORDER_TYPE_BUY else 'BUY'
    price = tick.bid if direction == 'SELL' else tick.ask

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": position.volume,
        "type": mt5.ORDER_TYPE_SELL if direction == 'SELL' else mt5.ORDER_TYPE_BUY,
        "position": position.ticket,
        "price": price,
        "deviation": ORDER_DEVIATION,
        "magic": MAGIC_NUMBER,
        "comment": f"close-{reason}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    if not SEND_ORDERS:
        print(f"🧪 [DRY RUN] Fermeture position {position.ticket} ({reason}) — non envoyée")
        return

    result = mt5.order_send(request)
    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"❌ Échec de la fermeture: {result.retcode if result else mt5.last_error()}")
    else:
        pnl_color = "🟢" if position.profit > 0 else "🔴"
        print(f"{pnl_color} Position {position.ticket} fermée ({reason}), PnL: ${position.profit:+.2f}")


def get_open_position():
    positions = mt5.positions_get(symbol=SYMBOL)
    if not positions:
        return None
    for p in positions:
        if p.magic == MAGIC_NUMBER:
            return p
    return None


def run():
    account = connect()
    risk_amount = account.balance * RISK_PERCENT
    active_indicators = sum(INDICATORS_ENABLED.values())

    mode_label = "⚠️ ENVOI REEL D'ORDRES" if SEND_ORDERS else "🧪 DRY RUN (simulation, aucun ordre envoyé)"
    print(f"🚀 Bot lancé — Risque/trade: ${risk_amount:,.2f} ({RISK_PERCENT*100:.1f}% du solde) — "
          f"Confluence mini: {MIN_CONFLUENCE_SCORE}/{active_indicators} — Mode: {mode_label}")
    print(f"⏱️  Décalage serveur -> EST configuré: {SERVER_TO_EST_OFFSET_HOURS}h — vérifie que c'est correct !")

    current_date = None
    daily_trades_count = 0
    or_high, or_low, or_size = None, None, None
    last_bar_time = None

    try:
        while True:
            df = fetch_bars()
            forming_bar_time = df.iloc[-1]['DATETIME']  # bougie en cours, encore incomplète

            # N'agir qu'une fois qu'une NOUVELLE bougie commence à se former, càd que
            # la précédente (df.iloc[-2]) vient de clôturer — c'est elle qu'on évalue.
            if forming_bar_time == last_bar_time:
                time_module.sleep(POLL_SECONDS)
                continue
            last_bar_time = forming_bar_time

            last_row = df.iloc[-2]
            bar_time = last_row['DATETIME']

            date = bar_time.date()
            time_est = last_row['TIME_EST'].time()

            if current_date != date:
                current_date = date
                daily_trades_count = 0
                or_high, or_low, or_size = None, None, None
                print(f"\n📅 Nouveau jour: {date}")

            if or_high is None and time_est >= NY_OPEN:
                day_data = df[df['DATETIME'].dt.date == date]
                or_high, or_low, or_size = calculate_opening_range(day_data)
                if or_high is not None:
                    print(f"📅 {date} - OR Calculé: High={or_high:.4f}, Low={or_low:.4f}, Size={or_size:.4f}")

            position = get_open_position()

            if (or_high is not None and position is None and
                    daily_trades_count < MAX_DAILY_TRADES and
                    NY_OPEN <= time_est <= NY_CLOSE):

                direction = None
                if last_row['CLOSE'] > or_high:
                    direction = 'BUY'
                elif last_row['CLOSE'] < or_low:
                    direction = 'SELL'

                if direction:
                    score, max_score, details = evaluate_confluence(last_row, direction)
                    if score >= MIN_CONFLUENCE_SCORE:
                        sl = or_low if direction == 'BUY' else or_high
                        entry_ref = or_high if direction == 'BUY' else or_low
                        tp = (entry_ref + RISK_REWARD_RATIO * or_size if direction == 'BUY'
                              else entry_ref - RISK_REWARD_RATIO * or_size)
                        stop_distance = abs(entry_ref - sl)
                        lot = calculate_lot_size(stop_distance, risk_amount)

                        if lot > 0:
                            emoji = '📈' if direction == 'BUY' else '📉'
                            print(f"{emoji} Signal {direction} confirmé (confluence {score}/{max_score}) "
                                  f"— {lot} lots, SL={sl:.3f}, TP={tp:.3f}")
                            sent = send_market_order(direction, lot, sl, tp, f"ORB-conf{score}-{max_score}")
                            if sent:
                                daily_trades_count += 1
                    else:
                        print(f"⏭️  Cassure {direction} ignorée — confluence insuffisante "
                              f"({score}/{max_score} < {MIN_CONFLUENCE_SCORE})")

            # Fermeture de fin de journée (le SL/TP posés à l'ouverture gèrent les 2 autres sorties)
            if position is not None and time_est >= DAY_CLOSE:
                close_position(position, "END_OF_DAY")

            # Ligne de statut à chaque bougie close, pour suivre l'activité en temps réel
            or_status = f"OR {or_low:.3f}-{or_high:.3f}" if or_high is not None else "OR: en attente"
            pos_status = f"position ouverte ({position.volume} lots)" if position is not None else "aucune position"
            in_session = "session active" if NY_OPEN <= time_est <= NY_CLOSE else "hors session"
            print(f"🕒 {bar_time} (EST {time_est.strftime('%H:%M')}) | Prix: {last_row['CLOSE']:.3f} | "
                  f"{or_status} | {pos_status} | {in_session} | Trades aujourd'hui: {daily_trades_count}/{MAX_DAILY_TRADES}")

            time_module.sleep(POLL_SECONDS)

    except KeyboardInterrupt:
        print("\n🛑 Arrêt du bot demandé (Ctrl+C)")
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    run()
