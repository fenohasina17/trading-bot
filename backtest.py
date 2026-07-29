import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

# Configuration pour afficher les graphiques
plt.rcParams['figure.figsize'] = [20, 16]
plt.rcParams['figure.dpi'] = 100

# Charger les données
try:
    df = pd.read_csv('XAUUSD_M5.csv', sep='\t')
    print("✅ Fichier de données chargé avec succès")
except FileNotFoundError:
    print("❌ Fichier non trouvé, utilisation des données d'exemple")
    # Créer un DataFrame avec vos données directement
    data = {
        'DATE': ['2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01', '2024.01.01'],
        'TIME': ['23:05:00', '23:06:00', '23:07:00', '23:08:00', '23:09:00', '23:10:00', '23:11:00', '23:12:00', '23:13:00', '23:14:00'],
        'OPEN': [2064.593, 2063.707, 2063.714, 2064.486, 2064.263, 2063.911, 2064.452, 2064.812, 2065.659, 2065.687],
        'HIGH': [2064.675, 2063.937, 2064.617, 2064.566, 2064.282, 2064.451, 2064.834, 2066.002, 2065.990, 2065.830],
        'LOW': [2063.803, 2063.297, 2063.714, 2064.311, 2063.904, 2063.830, 2064.383, 2064.761, 2065.581, 2065.152],
        'CLOSE': [2063.803, 2063.770, 2064.364, 2064.311, 2063.904, 2064.451, 2064.814, 2065.711, 2065.623, 2065.152],
        'TICKVOL': [41, 37, 47, 26, 24, 37, 33, 42, 33, 30],
        'VOL': [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        'SPREAD': [1498, 1388, 1298, 1262, 1237, 1198, 1163, 1139, 1130, 1124]
    }
    df = pd.DataFrame(data)

# Nettoyer les noms de colonnes
df.columns = [col.strip('<>') for col in df.columns]
print(f"Colonnes disponibles: {df.columns.tolist()}")

# Créer la colonne datetime
df['DATETIME'] = pd.to_datetime(df['DATE'] + ' ' + df['TIME'])
df = df.sort_values('DATETIME').reset_index(drop=True)

# Convertir en EST (New York time)
df['TIME_EST'] = df['DATETIME'] - pd.Timedelta(hours=5)

# Indicateurs techniques + filtre de confluence + paramètres de session,
# partagés avec live_trading.py (voir strategy.py)
from strategy import (
    NY_OPEN, NY_CLOSE, DAY_CLOSE, RISK_REWARD_RATIO, MAX_DAILY_TRADES,
    INDICATORS_ENABLED, MIN_CONFLUENCE_SCORE,
    add_indicators, calculate_opening_range, evaluate_confluence,
)

print("\n📐 Calcul des indicateurs (EMA, RSI, MACD, ATR, ADX, Bollinger, Stochastique, VWAP, Volume)...")
df = add_indicators(df)
print(f"✅ Indicateurs calculés — filtre de confluence: {MIN_CONFLUENCE_SCORE}/{sum(INDICATORS_ENABLED.values())} requis pour trader")

COMMISSION_PER_TRADE = 0  # Commission pour compte pro

# Prompt pour entrer le capital
print("\n💵 CONFIGURATION DU CAPITAL DE TRADING")
print("=" * 50)

while True:
    try:
        account_size_input = input("Entrez le capital de trading en dollars (ex: 10000): $")
        ACCOUNT_SIZE = float(account_size_input)
        if ACCOUNT_SIZE > 0:
            break
        else:
            print("❌ Veuillez entrer un montant positif.")
    except ValueError:
        print("❌ Veuillez entrer un nombre valide.")

print(f"✅ Capital configuré: ${ACCOUNT_SIZE:,.2f}")

# Prompt pour le pourcentage de risque
while True:
    try:
        risk_input = input("Entrez le pourcentage de risque par trade (défaut: 2%): ") or "2"
        RISK_PERCENT = float(risk_input) / 100
        if 0 < RISK_PERCENT <= 1:
            break
        else:
            print("❌ Le risque doit être entre 0.1% et 100%.")
    except ValueError:
        print("❌ Veuillez entrer un nombre valide.")

print(f"✅ Risque par trade configuré: {RISK_PERCENT*100}%")
print(f"💰 Montant risqué par trade: ${ACCOUNT_SIZE * RISK_PERCENT:,.2f}")
print()

def calculate_pnl(trade, exit_price):
    """Calcule le P&L d'un trade"""
    if trade['direction'] == 'BUY':
        pnl = (exit_price - trade['entry_price']) * trade['position_size']
    else:
        pnl = (trade['entry_price'] - exit_price) * trade['position_size']

    # Soustraire la commission
    pnl -= COMMISSION_PER_TRADE

    return pnl

def backtest_strategy(df):
    trades = []
    current_trade = None
    daily_trades_count = 0
    current_date = None
    or_high, or_low, or_size = None, None, None

    for i, row in df.iterrows():
        date = row['DATETIME'].date()
        time_est = row['TIME_EST'].time()

        # Réinitialiser à minuit
        if current_date != date:
            current_date = date
            daily_trades_count = 0
            or_high, or_low, or_size = None, None, None

        # Calculer l'OR seulement si pas encore calculé pour ce jour
        if or_high is None and time_est >= NY_OPEN:
            day_data = df[df['DATETIME'].dt.date == date]
            or_high, or_low, or_size = calculate_opening_range(day_data)
            if or_high is not None:
                print(f"📅 {date} - OR Calculé: High={or_high:.4f}, Low={or_low:.4f}, Size={or_size:.4f}")

        if or_high is None:
            continue

        # Vérifier la condition d'entrée (seulement entre 8h et 11h EST)
        if (current_trade is None and
            daily_trades_count < MAX_DAILY_TRADES and
            NY_OPEN <= time_est <= NY_CLOSE):

            # BUY Signal - Close au-dessus de l'OR High, confirmé par les indicateurs
            if row['CLOSE'] > or_high:
                score, max_score, details = evaluate_confluence(row, 'BUY')
                if score >= MIN_CONFLUENCE_SCORE:
                    entry_price = or_high  # Buy limit au top de l'OR
                    position_size = (ACCOUNT_SIZE * RISK_PERCENT) / (10 * or_size) if or_size > 0 else 0
                    target_price = entry_price + (RISK_REWARD_RATIO * or_size)

                    current_trade = {
                        'entry_date': row['DATETIME'],
                        'entry_price': entry_price,
                        'direction': 'BUY',
                        'or_high': or_high,
                        'or_low': or_low,
                        'or_size': or_size,
                        'position_size': position_size,
                        'target_price': target_price,
                        'risk_amount': ACCOUNT_SIZE * RISK_PERCENT,
                        'confluence_score': score,
                        'confluence_max': max_score,
                    }
                    daily_trades_count += 1
                    print(f"📈 BUY Signal - {row['DATETIME']}, Entry: {entry_price:.4f}, Target: {target_price:.4f}, "
                          f"Size: {position_size:.2f} lots, Confluence: {score}/{max_score}")

            # SELL Signal - Close en-dessous de l'OR Low, confirmé par les indicateurs
            elif row['CLOSE'] < or_low:
                score, max_score, details = evaluate_confluence(row, 'SELL')
                if score >= MIN_CONFLUENCE_SCORE:
                    entry_price = or_low  # Sell limit au bottom de l'OR
                    position_size = (ACCOUNT_SIZE * RISK_PERCENT) / (10 * or_size) if or_size > 0 else 0
                    target_price = entry_price - (RISK_REWARD_RATIO * or_size)

                    current_trade = {
                        'entry_date': row['DATETIME'],
                        'entry_price': entry_price,
                        'direction': 'SELL',
                        'or_high': or_high,
                        'or_low': or_low,
                        'or_size': or_size,
                        'position_size': position_size,
                        'target_price': target_price,
                        'risk_amount': ACCOUNT_SIZE * RISK_PERCENT,
                        'confluence_score': score,
                        'confluence_max': max_score,
                    }
                    daily_trades_count += 1
                    print(f"📉 SELL Signal - {row['DATETIME']}, Entry: {entry_price:.4f}, Target: {target_price:.4f}, "
                          f"Size: {position_size:.2f} lots, Confluence: {score}/{max_score}")

        # Gérer le trade en cours
        if current_trade is not None:
            exit_trade = False
            exit_reason = ""
            exit_price = row['CLOSE']

            # Condition de sortie a) - fermeture côté opposé
            if (current_trade['direction'] == 'BUY' and row['CLOSE'] < current_trade['or_low']):
                exit_reason = 'OPPOSITE_CLOSE'
                exit_trade = True
            elif (current_trade['direction'] == 'SELL' and row['CLOSE'] > current_trade['or_high']):
                exit_reason = 'OPPOSITE_CLOSE'
                exit_trade = True

            # Condition de sortie b) - target profit 1.5x OR
            elif (current_trade['direction'] == 'BUY' and row['HIGH'] >= current_trade['target_price']):
                exit_reason = 'TARGET_PROFIT'
                exit_price = current_trade['target_price']
                exit_trade = True
            elif (current_trade['direction'] == 'SELL' and row['LOW'] <= current_trade['target_price']):
                exit_reason = 'TARGET_PROFIT'
                exit_price = current_trade['target_price']
                exit_trade = True

            # Condition de sortie c) - fermeture de journée
            elif time_est >= DAY_CLOSE:
                exit_reason = 'END_OF_DAY'
                exit_trade = True

            if exit_trade:
                pnl = calculate_pnl(current_trade, exit_price)
                trade_result = {
                    **current_trade,
                    'exit_date': row['DATETIME'],
                    'exit_price': exit_price,
                    'exit_reason': exit_reason,
                    'pnl': pnl,
                    'commission': COMMISSION_PER_TRADE
                }
                trades.append(trade_result)
                pnl_color = "🟢" if pnl > 0 else "🔴"
                print(f"{pnl_color} Trade Closed - Reason: {exit_reason}, PnL: ${pnl:+.2f}")
                current_trade = None

    return pd.DataFrame(trades)

# Exécuter le backtest
print("🚀 Lancement du backtest...")
results = backtest_strategy(df)

# Créer le tableau de bord complet
def create_comprehensive_dashboard(results, df):
    if len(results) == 0:
        print("❌ Aucun trade à afficher")
        return

    # Préparer les données pour les graphiques
    results = results.sort_values('exit_date')
    results['pnl_cumulative'] = results['pnl'].cumsum()
    results['equity'] = ACCOUNT_SIZE + results['pnl_cumulative']
    results['return_percent'] = (results['pnl'] / ACCOUNT_SIZE) * 100
    results['cumulative_return'] = (results['pnl_cumulative'] / ACCOUNT_SIZE) * 100
    results['trade_number'] = range(1, len(results) + 1)
    results['is_winning'] = results['pnl'] > 0

    # Calcul des métriques de performance
    total_trades = len(results)
    winning_trades = len(results[results['pnl'] > 0])
    losing_trades = len(results[results['pnl'] < 0])
    win_rate = winning_trades / total_trades
    total_pnl = results['pnl'].sum()
    total_return = (total_pnl / ACCOUNT_SIZE) * 100
    avg_pnl = results['pnl'].mean()
    avg_return = results['return_percent'].mean()
    max_drawdown = (results['pnl_cumulative'] - results['pnl_cumulative'].expanding().max()).min()
    max_drawdown_percent = (max_drawdown / ACCOUNT_SIZE) * 100

    # Calcul du Profit Factor
    gains = results[results['pnl'] > 0]['pnl'].sum()
    pertes = -results[results['pnl'] < 0]['pnl'].sum()
    profit_factor = gains / pertes if pertes > 0 else float('inf')

    print(f"\n📊 CRÉATION DES GRAPHIQUES...")

    # Créer une seule grande figure avec 8 sous-graphiques (2x4)
    fig = plt.figure(figsize=(24, 14))

    # GRAPHIQUE 1: Équité et PnL Cumulé
    ax1 = plt.subplot(2, 4, 1)
    ax1.plot(results['exit_date'], results['equity'], linewidth=2, color='green', label='Équité')
    ax1.plot(results['exit_date'], results['pnl_cumulative'] + ACCOUNT_SIZE, linewidth=2, color='blue', label='PnL Cumulé', alpha=0.7)
    ax1.axhline(y=ACCOUNT_SIZE, color='red', linestyle='--', label='Capital Initial')
    ax1.set_title('Évolution de l\'Équité', fontsize=13, fontweight='bold')
    ax1.set_xlabel('Date')
    ax1.set_ylabel('Valeur ($)')
    ax1.legend()
    ax1.grid(True, alpha=0.3)
    plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45)

    # GRAPHIQUE 2: Distribution des PnL
    ax2 = plt.subplot(2, 4, 2)
    ax2.hist(results['pnl'], bins=20, alpha=0.7, color='green', edgecolor='black')
    ax2.axvline(x=0, color='red', linestyle='--', linewidth=2)
    ax2.axvline(x=avg_pnl, color='blue', linestyle='--', linewidth=2, label=f'Moyenne: ${avg_pnl:.2f}')
    ax2.set_title('Distribution des PnL par Trade', fontsize=13, fontweight='bold')
    ax2.set_xlabel('PnL ($)')
    ax2.set_ylabel('Nombre de Trades')
    ax2.legend()
    ax2.grid(True, alpha=0.3)

    # GRAPHIQUE 3: Performance par type de sortie
    ax3 = plt.subplot(2, 4, 3)
    exit_pnl = results.groupby('exit_reason')['pnl'].sum()
    colors = ['green' if x > 0 else 'red' for x in exit_pnl]
    bars = ax3.bar(exit_pnl.index, exit_pnl.values, color=colors, alpha=0.7)
    ax3.set_title('PnL par Raison de Sortie', fontsize=13, fontweight='bold')
    ax3.set_xlabel('Raison de Sortie')
    ax3.set_ylabel('PnL Total ($)')
    ax3.grid(True, alpha=0.3)
    # Ajouter les valeurs sur les barres
    for bar in bars:
        height = bar.get_height()
        ax3.text(bar.get_x() + bar.get_width()/2., height,
                f'${height:+.2f}',
                ha='center', va='bottom', fontweight='bold')
    plt.setp(ax3.xaxis.get_majorticklabels(), rotation=45)

    # GRAPHIQUE 4: Drawdown
    ax4 = plt.subplot(2, 4, 4)
    rolling_max = results['equity'].expanding().max()
    drawdown = (results['equity'] - rolling_max)
    ax4.fill_between(results['exit_date'], drawdown, 0, alpha=0.7, color='red')
    ax4.set_title('Drawdown - Pire Perte Temporaire', fontsize=13, fontweight='bold')
    ax4.set_xlabel('Date')
    ax4.set_ylabel('Drawdown ($)')
    ax4.grid(True, alpha=0.3)
    # Ajouter une annotation pour le drawdown maximum
    max_dd_date = results.loc[drawdown.idxmin(), 'exit_date']
    ax4.annotate(f'Max Drawdown: ${max_drawdown:.2f}',
                xy=(max_dd_date, max_drawdown),
                xytext=(max_dd_date, max_drawdown/2),
                arrowprops=dict(arrowstyle='->', color='black'),
                fontsize=11, fontweight='bold')
    plt.setp(ax4.xaxis.get_majorticklabels(), rotation=45)

    # GRAPHIQUE 5: Performance par direction
    ax5 = plt.subplot(2, 4, 5)
    direction_pnl = results.groupby('direction')['pnl'].sum()
    colors_dir = ['green' if x > 0 else 'red' for x in direction_pnl]
    bars_dir = ax5.bar(direction_pnl.index, direction_pnl.values, color=colors_dir, alpha=0.7)
    ax5.set_title('PnL par Direction de Trade', fontsize=13, fontweight='bold')
    ax5.set_xlabel('Direction')
    ax5.set_ylabel('PnL Total ($)')
    ax5.grid(True, alpha=0.3)
    # Ajouter les valeurs sur les barres
    for bar in bars_dir:
        height = bar.get_height()
        ax5.text(bar.get_x() + bar.get_width()/2., height,
                f'${height:+.2f}',
                ha='center', va='bottom', fontweight='bold')

    # GRAPHIQUE 6: Trades gagnants vs perdants
    ax6 = plt.subplot(2, 4, 6)
    labels = ['Gagnants', 'Perdants']
    sizes = [winning_trades, losing_trades]
    colors_pie = ['lightgreen', 'lightcoral']
    wedges, texts, autotexts = ax6.pie(sizes, labels=labels, colors=colors_pie, autopct='%1.1f%%', startangle=90)
    ax6.set_title('Répartition Trades Gagnants/Perdants', fontsize=13, fontweight='bold')
    # Rendre les pourcentages plus visibles
    for autotext in autotexts:
        autotext.set_color('white')
        autotext.set_fontweight('bold')

    # GRAPHIQUE 7: PnL moyen par score de confluence
    ax7 = plt.subplot(2, 4, 7)
    if 'confluence_score' in results.columns:
        confluence_pnl = results.groupby('confluence_score')['pnl'].mean()
        colors_conf = ['green' if x > 0 else 'red' for x in confluence_pnl]
        ax7.bar(confluence_pnl.index.astype(str), confluence_pnl.values, color=colors_conf, alpha=0.7)
    ax7.set_title('PnL Moyen par Score de Confluence', fontsize=13, fontweight='bold')
    ax7.set_xlabel('Score de Confluence')
    ax7.set_ylabel('PnL Moyen ($)')
    ax7.grid(True, alpha=0.3)

    # GRAPHIQUE 8: Taux de réussite par score de confluence
    ax8 = plt.subplot(2, 4, 8)
    if 'confluence_score' in results.columns:
        confluence_wr = results.groupby('confluence_score')['is_winning'].mean() * 100
        ax8.bar(confluence_wr.index.astype(str), confluence_wr.values, color='steelblue', alpha=0.7)
        ax8.axhline(y=50, color='red', linestyle='--', alpha=0.5)
    ax8.set_title('Taux de Réussite par Score de Confluence', fontsize=13, fontweight='bold')
    ax8.set_xlabel('Score de Confluence')
    ax8.set_ylabel('Taux de Réussite (%)')
    ax8.grid(True, alpha=0.3)

    # Ajuster l'espacement entre les sous-graphiques
    plt.tight_layout()

    # Afficher tous les graphiques en une seule fenêtre
    plt.show()

    # Affichage des métriques détaillées
    print("=" * 80)
    print("📊 TABLEAU DE BORD - M5 OPENING RANGE BREAK + FILTRE MULTI-INDICATEURS")
    print("=" * 80)

    # Configuration
    print(f"\n⚙️ CONFIGURATION:")
    print(f"   • Capital Initial: ${ACCOUNT_SIZE:,.2f}")
    print(f"   • Risque par Trade: {RISK_PERCENT*100}%")
    print(f"   • Risk/Reward: 1:{RISK_REWARD_RATIO}")
    print(f"   • Commission par Trade: ${COMMISSION_PER_TRADE}")
    active_indicators = [name for name, enabled in INDICATORS_ENABLED.items() if enabled]
    print(f"   • Indicateurs actifs ({len(active_indicators)}): {', '.join(active_indicators)}")
    print(f"   • Score de confluence minimum: {MIN_CONFLUENCE_SCORE}/{len(active_indicators)}")

    # Métriques principales
    print(f"\n📈 MÉTRIQUES DE PERFORMANCE:")
    print(f"   • Total Trades: {total_trades}")
    print(f"   • Taux de Réussite: {win_rate:.2%}")
    print(f"   • PnL Total: ${total_pnl:+.2f}")
    print(f"   • Return Total: {total_return:+.2f}%")
    print(f"   • PnL Moyen par Trade: ${avg_pnl:+.2f}")
    print(f"   • Plus Gros Gain: ${results['pnl'].max():.2f}")
    print(f"   • Plus Grosse Perte: ${results['pnl'].min():.2f}")
    print(f"   • Drawdown Maximum: ${max_drawdown:+.2f} ({max_drawdown_percent:+.2f}%)")
    print(f"   • Profit Factor: {profit_factor:.2f}")

    # Équité finale
    final_equity = ACCOUNT_SIZE + total_pnl
    print(f"   • Équité Finale: ${final_equity:,.2f}")

    # Analyse détaillée
    print(f"\n📊 ANALYSE DÉTAILLÉE:")
    avg_win = results[results['pnl'] > 0]['pnl'].mean()
    avg_loss = results[results['pnl'] < 0]['pnl'].mean()
    print(f"   • Trades Gagnants: {winning_trades} (moyenne: ${avg_win:+.2f})")
    print(f"   • Trades Perdants: {losing_trades} (moyenne: ${avg_loss:+.2f})")

    # Performance par raison de sortie
    print(f"\n🔚 PERFORMANCE PAR RAISON DE SORTIE:")
    exit_stats = results.groupby('exit_reason').agg({
        'pnl': ['count', 'sum', 'mean']
    }).round(2)
    print(exit_stats)

    # Performance par direction
    print(f"\n📈 PERFORMANCE PAR DIRECTION:")
    direction_stats = results.groupby('direction').agg({
        'pnl': ['count', 'sum', 'mean']
    }).round(2)
    print(direction_stats)

    # Performance par score de confluence
    if 'confluence_score' in results.columns:
        print(f"\n🎯 PERFORMANCE PAR SCORE DE CONFLUENCE:")
        confluence_stats = results.groupby('confluence_score').agg(
            trades=('pnl', 'count'),
            win_rate=('is_winning', 'mean'),
            pnl_total=('pnl', 'sum'),
            pnl_moyen=('pnl', 'mean'),
        ).round(2)
        print(confluence_stats)

    # Statistiques des OR
    print(f"\n📏 STATISTIQUES OPENING RANGE:")
    print(f"   • Taille moyenne OR: {results['or_size'].mean():.4f}")
    print(f"   • Taille max OR: {results['or_size'].max():.4f}")
    print(f"   • Taille min OR: {results['or_size'].min():.4f}")
    print(f"   • Taille moyenne position: {results['position_size'].mean():.2f} lots")

# Afficher les résultats
if len(results) > 0:
    print(f"\n✅ Backtest terminé avec {len(results)} trades générés")
    create_comprehensive_dashboard(results, df)

    # Sauvegarder les résultats
    results.to_csv('resultats_opening_range.csv', index=False)
    print(f"\n💾 Résultats sauvegardés dans 'resultats_opening_range.csv'")

else:
    print("❌ Aucun trade généré avec les paramètres actuels")
    print(f"\n📅 Période des données: {df['DATETIME'].min()} à {df['DATETIME'].max()}")
    print(f"📊 Nombre total de bougies: {len(df)}")
    print(f"💰 Plage de prix: {df['LOW'].min():.2f} - {df['HIGH'].max():.2f}")
    print(f"💡 Astuce: essayez de réduire MIN_CONFLUENCE_SCORE (actuellement {MIN_CONFLUENCE_SCORE}) si aucun trade n'est généré")

print("\n🎯 Stratégie M5 Opening Range Break + Confluence Multi-Indicateurs terminée!")
