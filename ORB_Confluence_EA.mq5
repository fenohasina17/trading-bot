//+------------------------------------------------------------------+
//| ORB_Confluence_EA.mq5                                            |
//| Stratégie M5 Opening Range Break + Confluence Multi-Indicateurs  |
//| Portage MQL5 de strategy.py / live_trading.py (bot Python).      |
//| A attacher sur un graphique XAUUSD en période M5.                |
//|                                                                    |
//| Compte démo requis par défaut (voir InpAllowRealAccount).         |
//| InpSendOrders=false par défaut = dry run (affiche les signaux    |
//| sans envoyer d'ordre) — passe à true une fois rassuré.           |
//+------------------------------------------------------------------+
#property copyright "Portage MQL5 de la stratégie ORB + confluence"
#property version   "1.00"

#include <Trade\Trade.mqh>
CTrade trade;

//================== PARAMETRES ==================
input group "Compte / Sécurité"
input bool   InpAllowRealAccount   = false;  // Autoriser un compte réel (déconseillé sans validation démo)
input bool   InpSendOrders         = false;  // false = dry run (affiche les signaux sans trader)
input ulong  InpMagicNumber        = 20260728;

input group "Session (heure EST New York)"
input int    InpNYOpenHour     = 8;
input int    InpNYOpenMinute   = 0;
input int    InpNYCloseHour    = 11;
input int    InpNYCloseMinute  = 0;
input int    InpDayCloseHour   = 23;
input int    InpDayCloseMinute = 55;
input double InpServerToESTOffsetHours = -7.0; // heure_NY - heure_serveur MT5 : à VERIFIER toi-même

input group "Gestion du risque"
input double InpRiskPercent     = 2.0;   // % du solde risqué par trade
input double InpRiskRewardRatio = 1.5;
input int    InpMaxDailyTrades  = 5;

input group "Filtre de confluence"
input int    InpMinConfluenceScore = 5;  // score mini requis pour trader (sur le nb d'indicateurs actifs)
input bool   InpUseEmaTrend       = true;
input bool   InpUseEmaCross       = true;
input bool   InpUseRSI            = true;
input bool   InpUseMACD           = true;
input bool   InpUseADX            = true;
input bool   InpUseVWAP           = true;
input bool   InpUseVolume         = true;
input bool   InpUseStochastic     = true;
input bool   InpUseBollinger      = true;
input bool   InpUseATRVolatility  = true;
input double InpADXThreshold      = 20.0;
input double InpRSIOverbought     = 75.0;
input double InpRSIOversold       = 25.0;

//================== HANDLES INDICATEURS ==================
int h_emaFast, h_emaSlow, h_emaTrend, h_rsi, h_macd, h_atr, h_adx, h_bands, h_stoch;

input group "Affichage graphique"
input bool   InpShowIndicatorsOnChart = true;   // Affiche EMA/Bollinger/RSI/MACD/ADX/Stoch/ATR sur le graphique
input bool   InpDrawOrZone            = true;   // Dessine la zone de l'Opening Range
input bool   InpDrawTradeMarkers      = true;   // Dessine les flèches d'entrée/sortie + lignes SL/TP

//================== ETAT GLOBAL ==================
datetime g_lastBarTime      = 0;
datetime g_orBarTime        = 0;
long     g_currentDaySerial = -1;
int      g_dailyTradesCount = 0;
bool     g_orCalculated     = false;
double   g_orHigh = 0, g_orLow = 0, g_orSize = 0;
ulong    g_trackedTicket    = 0;

//+------------------------------------------------------------------+
int OnInit()
{
   if(_Period != PERIOD_M5)
      Print("⚠️ Cet EA est conçu pour un graphique M5. Période actuelle: ", EnumToString(_Period));

   if(!InpAllowRealAccount && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
   {
      Print("🛑 Ce compte n'est PAS un compte démo. Par sécurité, l'EA refuse de s'initialiser. ",
            "Passe InpAllowRealAccount=true en connaissance de cause pour trader en réel.");
      return INIT_FAILED;
   }

   h_emaFast  = iMA(_Symbol, PERIOD_M5, 20, 0, MODE_EMA, PRICE_CLOSE);
   h_emaSlow  = iMA(_Symbol, PERIOD_M5, 50, 0, MODE_EMA, PRICE_CLOSE);
   h_emaTrend = iMA(_Symbol, PERIOD_M5, 200, 0, MODE_EMA, PRICE_CLOSE);
   h_rsi      = iRSI(_Symbol, PERIOD_M5, 14, PRICE_CLOSE);
   h_macd     = iMACD(_Symbol, PERIOD_M5, 12, 26, 9, PRICE_CLOSE);
   h_atr      = iATR(_Symbol, PERIOD_M5, 14);
   h_adx      = iADX(_Symbol, PERIOD_M5, 14);
   h_bands    = iBands(_Symbol, PERIOD_M5, 20, 0, 2.0, PRICE_CLOSE);
   h_stoch    = iStochastic(_Symbol, PERIOD_M5, 14, 3, 1, MODE_SMA, STO_LOWHIGH);

   if(h_emaFast==INVALID_HANDLE || h_emaSlow==INVALID_HANDLE || h_emaTrend==INVALID_HANDLE ||
      h_rsi==INVALID_HANDLE || h_macd==INVALID_HANDLE || h_atr==INVALID_HANDLE ||
      h_adx==INVALID_HANDLE || h_bands==INVALID_HANDLE || h_stoch==INVALID_HANDLE)
   {
      Print("❌ Échec de création d'un handle d'indicateur");
      return INIT_FAILED;
   }

   trade.SetExpertMagicNumber(InpMagicNumber);

   if(InpShowIndicatorsOnChart)
   {
      // Overlay sur le graphique principal (fenêtre 0)
      ChartIndicatorAdd(0, 0, h_emaFast);
      ChartIndicatorAdd(0, 0, h_emaSlow);
      ChartIndicatorAdd(0, 0, h_emaTrend);
      ChartIndicatorAdd(0, 0, h_bands);
      // Chaque oscillateur dans sa propre sous-fenêtre
      ChartIndicatorAdd(0, 1, h_rsi);
      ChartIndicatorAdd(0, 2, h_macd);
      ChartIndicatorAdd(0, 3, h_adx);
      ChartIndicatorAdd(0, 4, h_stoch);
      ChartIndicatorAdd(0, 5, h_atr);
      ChartRedraw(0);
   }

   PrintFormat("✅ EA initialisé — Risque: %.1f%%, Confluence mini: %d, Mode: %s",
               InpRiskPercent, InpMinConfluenceScore, InpSendOrders ? "ENVOI REEL D'ORDRES" : "DRY RUN");
   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   IndicatorRelease(h_emaFast);
   IndicatorRelease(h_emaSlow);
   IndicatorRelease(h_emaTrend);
   IndicatorRelease(h_rsi);
   IndicatorRelease(h_macd);
   IndicatorRelease(h_atr);
   IndicatorRelease(h_adx);
   IndicatorRelease(h_bands);
   IndicatorRelease(h_stoch);
   Comment("");
}

//================== HELPERS TEMPS ==================
// Décalage heure serveur -> EST. Les résets journaliers (OR, compteur de trades)
// utilisent le jour "brut" du serveur, comme dans strategy.py/backtest.py
// (df['DATETIME'].dt.date, pas TIME_EST) ; seule la fenêtre de session utilise l'EST.
datetime ServerToEST(datetime serverTime)
{
   long offsetSeconds = (long)MathRound(InpServerToESTOffsetHours * 3600.0);
   return serverTime + offsetSeconds;
}

int MinutesOfDay(datetime t)
{
   MqlDateTime dt;
   TimeToStruct(t, dt);
   return dt.hour*60 + dt.min;
}

long DaySerial(datetime t)
{
   return (long)(t / 86400);
}

//================== VALEURS INDICATEURS (bougie clôturée = shift 1) ==================
struct SIndicatorValues
{
   double close;
   long   tickVolume;
   double emaFast, emaSlow, emaTrend;
   double rsi;
   double macdHist;
   double atr, atrMa;
   double adx, plusDi, minusDi;
   double bbMid;
   double stochK, stochD;
   double vwap;
   double volMa;
};

bool CopyOne(int handle, int bufferIndex, int shift, double &outValue)
{
   double buf[];
   ArraySetAsSeries(buf, true);
   if(CopyBuffer(handle, bufferIndex, shift, 1, buf) != 1)
      return false;
   outValue = buf[0];
   return true;
}

bool CalculateRollingAverage(int handle, int bufferIndex, int period, double &outValue)
{
   double buf[];
   ArraySetAsSeries(buf, true);
   if(CopyBuffer(handle, bufferIndex, 1, period, buf) != period)
      return false;
   double sum = 0;
   for(int i = 0; i < period; i++) sum += buf[i];
   outValue = sum / period;
   return true;
}

bool CalculateVolumeAverage(int period, double &outValue)
{
   long volumes[];
   ArraySetAsSeries(volumes, true);
   if(CopyTickVolume(_Symbol, PERIOD_M5, 1, period, volumes) != period)
      return false;
   double sum = 0;
   for(int i = 0; i < period; i++) sum += (double)volumes[i];
   outValue = sum / period;
   return true;
}

// VWAP journalier, réinitialisé au jour "brut" serveur (cohérent avec strategy.py)
bool CalculateVWAP(double &outValue)
{
   MqlRates rates[];
   ArraySetAsSeries(rates, true);
   int copied = CopyRates(_Symbol, PERIOD_M5, 1, 400, rates);
   if(copied <= 0) return false;

   long todaySerial = DaySerial(rates[0].time);
   double cumTpv = 0, cumVol = 0;
   for(int i = 0; i < copied; i++)
   {
      if(DaySerial(rates[i].time) != todaySerial)
         break;
      double typicalPrice = (rates[i].high + rates[i].low + rates[i].close) / 3.0;
      cumTpv += typicalPrice * (double)rates[i].tick_volume;
      cumVol += (double)rates[i].tick_volume;
   }
   if(cumVol <= 0) return false;
   outValue = cumTpv / cumVol;
   return true;
}

bool GetIndicatorValues(SIndicatorValues &v)
{
   double macdMain, macdSignal;
   bool ok = true;
   ok &= CopyOne(h_emaFast, 0, 1, v.emaFast);
   ok &= CopyOne(h_emaSlow, 0, 1, v.emaSlow);
   ok &= CopyOne(h_emaTrend, 0, 1, v.emaTrend);
   ok &= CopyOne(h_rsi, 0, 1, v.rsi);
   ok &= CopyOne(h_macd, 0, 1, macdMain);
   ok &= CopyOne(h_macd, 1, 1, macdSignal);
   ok &= CopyOne(h_atr, 0, 1, v.atr);
   ok &= CopyOne(h_adx, 0, 1, v.adx);
   ok &= CopyOne(h_adx, 1, 1, v.plusDi);
   ok &= CopyOne(h_adx, 2, 1, v.minusDi);
   ok &= CopyOne(h_bands, 0, 1, v.bbMid);
   ok &= CopyOne(h_stoch, 0, 1, v.stochK);
   ok &= CopyOne(h_stoch, 1, 1, v.stochD);
   ok &= CalculateRollingAverage(h_atr, 0, 50, v.atrMa);
   ok &= CalculateVolumeAverage(20, v.volMa);
   ok &= CalculateVWAP(v.vwap);
   if(!ok) return false;

   v.macdHist    = macdMain - macdSignal;
   v.close       = iClose(_Symbol, PERIOD_M5, 1);
   v.tickVolume  = iVolume(_Symbol, PERIOD_M5, 1);

   return true;
}

//================== CONFLUENCE ==================
int EvaluateConfluence(const SIndicatorValues &v, string direction, int &maxScoreOut)
{
   int score = 0, maxScore = 0;
   bool isBuy = (direction == "BUY");

   if(InpUseEmaTrend)
   {
      maxScore++;
      if(isBuy ? v.close > v.emaTrend : v.close < v.emaTrend) score++;
   }
   if(InpUseEmaCross)
   {
      maxScore++;
      if(isBuy ? v.emaFast > v.emaSlow : v.emaFast < v.emaSlow) score++;
   }
   if(InpUseRSI)
   {
      maxScore++;
      if(isBuy ? (v.rsi > 50 && v.rsi < InpRSIOverbought) : (v.rsi < 50 && v.rsi > InpRSIOversold)) score++;
   }
   if(InpUseMACD)
   {
      maxScore++;
      if(isBuy ? v.macdHist > 0 : v.macdHist < 0) score++;
   }
   if(InpUseADX)
   {
      maxScore++;
      if(v.adx > InpADXThreshold && (isBuy ? v.plusDi > v.minusDi : v.minusDi > v.plusDi)) score++;
   }
   if(InpUseVWAP)
   {
      maxScore++;
      if(isBuy ? v.close > v.vwap : v.close < v.vwap) score++;
   }
   if(InpUseVolume)
   {
      maxScore++;
      if((double)v.tickVolume > v.volMa) score++;
   }
   if(InpUseStochastic)
   {
      maxScore++;
      if(isBuy ? (v.stochK > v.stochD && v.stochK < 80) : (v.stochK < v.stochD && v.stochK > 20)) score++;
   }
   if(InpUseBollinger)
   {
      maxScore++;
      if(isBuy ? v.close > v.bbMid : v.close < v.bbMid) score++;
   }
   if(InpUseATRVolatility)
   {
      maxScore++;
      if(v.atr > v.atrMa) score++;
   }

   maxScoreOut = maxScore;
   return score;
}

//================== OPENING RANGE ==================
void CalculateOpeningRange()
{
   g_orBarTime = iTime(_Symbol, PERIOD_M5, 1);
   g_orHigh = iHigh(_Symbol, PERIOD_M5, 1);
   g_orLow  = iLow(_Symbol, PERIOD_M5, 1);
   g_orSize = g_orHigh - g_orLow;
   g_orCalculated = true;
   PrintFormat("📅 OR Calculé: High=%.4f, Low=%.4f, Size=%.4f", g_orHigh, g_orLow, g_orSize);
   UpdateOpeningRangeZone();
}

//================== OBJETS GRAPHIQUES ==================
// Rectangle de l'OR, étiré vers la droite à chaque nouvelle bougie tant que la
// session est active — reste affiché ensuite comme historique visuel (comme les
// zones colorées sur un graphique de référence).
void UpdateOpeningRangeZone()
{
   if(!InpDrawOrZone || !g_orCalculated) return;

   string name = "ORB_Zone_" + IntegerToString(g_currentDaySerial);
   if(ObjectFind(0, name) < 0)
   {
      ObjectCreate(0, name, OBJ_RECTANGLE, 0, g_orBarTime, g_orHigh, g_orBarTime, g_orLow);
      ObjectSetInteger(0, name, OBJPROP_COLOR, clrDodgerBlue);
      ObjectSetInteger(0, name, OBJPROP_FILL, true);
      ObjectSetInteger(0, name, OBJPROP_BACK, true);
      ObjectSetInteger(0, name, OBJPROP_WIDTH, 1);
      ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   }
   datetime rightEdge = iTime(_Symbol, PERIOD_M5, 0);
   ObjectMove(0, name, 1, rightEdge, g_orLow);
}

void DrawEntryMarker(string direction, datetime t, double price, int score, int maxScore)
{
   if(!InpDrawTradeMarkers) return;

   string name = StringFormat("ORB_Entry_%s_%s", TimeToString(t, TIME_DATE|TIME_SECONDS), direction);
   ENUM_OBJECT arrowType = (direction == "BUY") ? OBJ_ARROW_BUY : OBJ_ARROW_SELL;
   ObjectCreate(0, name, arrowType, 0, t, price);
   ObjectSetInteger(0, name, OBJPROP_COLOR, direction=="BUY" ? clrLime : clrRed);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, 3);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);

   string labelName = name + "_lbl";
   ObjectCreate(0, labelName, OBJ_TEXT, 0, t, price);
   ObjectSetString(0, labelName, OBJPROP_TEXT, StringFormat(" conf %d/%d", score, maxScore));
   ObjectSetInteger(0, labelName, OBJPROP_COLOR, clrYellow);
   ObjectSetInteger(0, labelName, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, labelName, OBJPROP_ANCHOR, direction=="BUY" ? ANCHOR_LEFT_UPPER : ANCHOR_LEFT_LOWER);
   ObjectSetInteger(0, labelName, OBJPROP_SELECTABLE, false);
}

void DrawExitMarker(datetime t, double price, double profit)
{
   if(!InpDrawTradeMarkers) return;

   string name = "ORB_Exit_" + TimeToString(t, TIME_DATE|TIME_SECONDS);
   ObjectCreate(0, name, OBJ_TEXT, 0, t, price);
   ObjectSetString(0, name, OBJPROP_TEXT, StringFormat(" %s $%.2f", profit>0?"✔":"✘", profit));
   ObjectSetInteger(0, name, OBJPROP_COLOR, profit>0 ? clrLime : clrRed);
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
}

void DrawSLTPLines(double sl, double tp)
{
   if(!InpDrawTradeMarkers) return;

   ObjectCreate(0, "ORB_SL", OBJ_HLINE, 0, 0, sl);
   ObjectSetInteger(0, "ORB_SL", OBJPROP_COLOR, clrRed);
   ObjectSetInteger(0, "ORB_SL", OBJPROP_STYLE, STYLE_DASH);
   ObjectSetInteger(0, "ORB_SL", OBJPROP_SELECTABLE, false);

   ObjectCreate(0, "ORB_TP", OBJ_HLINE, 0, 0, tp);
   ObjectSetInteger(0, "ORB_TP", OBJPROP_COLOR, clrLime);
   ObjectSetInteger(0, "ORB_TP", OBJPROP_STYLE, STYLE_DASH);
   ObjectSetInteger(0, "ORB_TP", OBJPROP_SELECTABLE, false);
}

void RemoveSLTPLines()
{
   ObjectDelete(0, "ORB_SL");
   ObjectDelete(0, "ORB_TP");
}

// Cherche la sortie (deal DEAL_ENTRY_OUT) d'une position pour logguer/dessiner le
// résultat, que la fermeture vienne du SL, du TP ou de la fermeture de fin de
// journée par l'EA — un seul point de log pour tous les cas.
void ReportClosedPosition(ulong ticket)
{
   if(!HistorySelectByPosition(ticket)) return;
   int deals = HistoryDealsTotal();
   for(int i = 0; i < deals; i++)
   {
      ulong dealTicket = HistoryDealGetTicket(i);
      if((ENUM_DEAL_ENTRY)HistoryDealGetInteger(dealTicket, DEAL_ENTRY) != DEAL_ENTRY_OUT) continue;

      double profit = HistoryDealGetDouble(dealTicket, DEAL_PROFIT);
      double exitPrice = HistoryDealGetDouble(dealTicket, DEAL_PRICE);
      datetime exitTime = (datetime)HistoryDealGetInteger(dealTicket, DEAL_TIME);
      ENUM_DEAL_REASON reason = (ENUM_DEAL_REASON)HistoryDealGetInteger(dealTicket, DEAL_REASON);

      string reasonText = "MANUEL";
      if(reason == DEAL_REASON_SL) reasonText = "STOP_LOSS";
      else if(reason == DEAL_REASON_TP) reasonText = "TARGET_PROFIT";
      else if(reason == DEAL_REASON_EXPERT) reasonText = "END_OF_DAY";

      PrintFormat("%s Position %I64u fermée (%s), PnL: $%.2f", profit>0?"🟢":"🔴", ticket, reasonText, profit);
      DrawExitMarker(exitTime, exitPrice, profit);
   }
}

//================== TAILLE DE POSITION ==================
double NormalizeLot(double lot)
{
   double vmin  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double vmax  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double vstep = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   lot = MathMax(vmin, MathMin(vmax, lot));
   if(vstep > 0) lot = MathRound(lot/vstep) * vstep;
   return NormalizeDouble(lot, 2);
}

double CalculateLotSize(double stopDistance, double riskAmount)
{
   double tickSize  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(stopDistance <= 0 || tickSize <= 0) return 0.0;
   double ticks = stopDistance / tickSize;
   double lossPerLot = ticks * tickValue;
   if(lossPerLot <= 0) return 0.0;
   return NormalizeLot(riskAmount / lossPerLot);
}

//================== ORDRES ==================
bool GetOpenPosition(ulong &ticketOut)
{
   for(int i = PositionsTotal()-1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == (long)InpMagicNumber)
      {
         ticketOut = ticket;
         return true;
      }
   }
   return false;
}

bool SendMarketOrder(string direction, double lot, double sl, double tp, string comment)
{
   if(!InpSendOrders)
   {
      PrintFormat("🧪 [DRY RUN] Ordre %s %.2f lots SL=%.3f TP=%.3f — non envoyé", direction, lot, sl, tp);
      return true;
   }

   bool ok;
   if(direction == "BUY")
      ok = trade.Buy(lot, _Symbol, 0.0, sl, tp, comment);
   else
      ok = trade.Sell(lot, _Symbol, 0.0, sl, tp, comment);

   if(!ok)
   {
      PrintFormat("❌ Échec de l'ordre %s: %d - %s", direction, trade.ResultRetcode(), trade.ResultRetcodeDescription());
      return false;
   }
   PrintFormat("✅ Ordre exécuté: %s %.2f lots (ticket %I64u)", direction, lot, trade.ResultOrder());
   return true;
}

// Ferme la position sans logguer elle-même le résultat : la détection de fermeture
// dans OnTick appelle ReportClosedPosition() au tick suivant, pour un log/dessin
// unique quel que soit le déclencheur (SL, TP ou cette fermeture de fin de journée).
void CloseOpenPositions(string reason)
{
   for(int i = PositionsTotal()-1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol || PositionGetInteger(POSITION_MAGIC) != (long)InpMagicNumber)
         continue;

      if(!InpSendOrders)
      {
         PrintFormat("🧪 [DRY RUN] Fermeture position %I64u (%s) — non envoyée", ticket, reason);
         continue;
      }
      if(!trade.PositionClose(ticket))
         PrintFormat("❌ Échec de la fermeture: %d", trade.ResultRetcode());
   }
}

//================== BOUCLE PRINCIPALE ==================
void OnTick()
{
   datetime formingBarTime = iTime(_Symbol, PERIOD_M5, 0);
   if(formingBarTime == g_lastBarTime)
      return; // toujours sur la même bougie, rien de nouveau à évaluer
   g_lastBarTime = formingBarTime;

   datetime closedBarTime = iTime(_Symbol, PERIOD_M5, 1);
   int  minutesEST = MinutesOfDay(ServerToEST(closedBarTime));
   long daySerial  = DaySerial(closedBarTime); // jour "brut" serveur, cf. strategy.py

   int nyOpenMin   = InpNYOpenHour*60 + InpNYOpenMinute;
   int nyCloseMin  = InpNYCloseHour*60 + InpNYCloseMinute;
   int dayCloseMin = InpDayCloseHour*60 + InpDayCloseMinute;

   if(daySerial != g_currentDaySerial)
   {
      g_currentDaySerial = daySerial;
      g_dailyTradesCount = 0;
      g_orCalculated = false;
      g_orHigh = 0; g_orLow = 0; g_orSize = 0;
      PrintFormat("📅 Nouveau jour: %s", TimeToString(closedBarTime, TIME_DATE));
   }

   if(!g_orCalculated && minutesEST >= nyOpenMin)
      CalculateOpeningRange();
   else if(g_orCalculated)
      UpdateOpeningRangeZone();

   ulong currentTicket = 0;
   bool hasPosition = GetOpenPosition(currentTicket);

   // La position suivie a disparu depuis le dernier tick (SL/TP touché, ou
   // fermeture de fin de journée qu'on vient de déclencher) -> log + dessin unifiés
   if(g_trackedTicket != 0 && currentTicket != g_trackedTicket)
   {
      ReportClosedPosition(g_trackedTicket);
      RemoveSLTPLines();
      g_trackedTicket = 0;
   }
   if(hasPosition)
      g_trackedTicket = currentTicket;

   if(g_orCalculated && !hasPosition && g_dailyTradesCount < InpMaxDailyTrades &&
      minutesEST >= nyOpenMin && minutesEST <= nyCloseMin)
   {
      double closePrice = iClose(_Symbol, PERIOD_M5, 1);
      string direction = "";
      if(closePrice > g_orHigh) direction = "BUY";
      else if(closePrice < g_orLow) direction = "SELL";

      if(direction != "")
      {
         SIndicatorValues v;
         if(GetIndicatorValues(v))
         {
            int maxScore;
            int score = EvaluateConfluence(v, direction, maxScore);

            if(score >= InpMinConfluenceScore)
            {
               double sl = (direction=="BUY") ? g_orLow : g_orHigh;
               double entryRef = (direction=="BUY") ? g_orHigh : g_orLow;
               double tp = (direction=="BUY") ? entryRef + InpRiskRewardRatio*g_orSize
                                               : entryRef - InpRiskRewardRatio*g_orSize;
               double stopDistance = MathAbs(entryRef - sl);
               double riskAmount = AccountInfoDouble(ACCOUNT_BALANCE) * (InpRiskPercent/100.0);
               double lot = CalculateLotSize(stopDistance, riskAmount);

               if(lot > 0)
               {
                  PrintFormat("%s Signal %s confirmé (confluence %d/%d) — %.2f lots, SL=%.3f, TP=%.3f",
                              direction=="BUY" ? "📈" : "📉", direction, score, maxScore, lot, sl, tp);
                  string cmt = StringFormat("ORB-conf%d-%d", score, maxScore);
                  if(SendMarketOrder(direction, lot, sl, tp, cmt))
                  {
                     g_dailyTradesCount++;
                     DrawEntryMarker(direction, closedBarTime, entryRef, score, maxScore);
                     if(InpSendOrders) DrawSLTPLines(sl, tp);
                  }
               }
            }
            else
            {
               PrintFormat("⏭️ Cassure %s ignorée — confluence insuffisante (%d/%d < %d)",
                           direction, score, maxScore, InpMinConfluenceScore);
            }
         }
      }
   }

   if(hasPosition && minutesEST >= dayCloseMin)
      CloseOpenPositions("END_OF_DAY");

   // Statut affiché directement sur le graphique, mis à jour à chaque bougie M5
   string orText = g_orCalculated ? StringFormat("%.3f - %.3f", g_orLow, g_orHigh) : "en attente";
   string posText = hasPosition ? "position ouverte" : "aucune position";
   string sessionText = (minutesEST >= nyOpenMin && minutesEST <= nyCloseMin) ? "session active" : "hors session";
   Comment(StringFormat(
      "ORB Confluence EA\nHeure EST: %02d:%02d\nOR: %s\n%s | %s\nTrades aujourd'hui: %d/%d\nMode: %s",
      minutesEST/60, minutesEST%60,
      orText, posText, sessionText, g_dailyTradesCount, InpMaxDailyTrades,
      InpSendOrders ? "ENVOI REEL" : "DRY RUN"));
}
