"""IsidroV1 — trend-following con gestion de riesgo real.

Diseno honesto (no promete edge): lo que distingue a esta de la SampleStrategy no es
una senial magica, sino disciplina:
  - solo opera A FAVOR de la tendencia (precio sobre EMA200 y EMA50) -> evita comprar
    en mercados bajistas, que es donde la SampleStrategy se desangra.
  - entra en pullback (RSI sale de sobreventa) -> mejor precio que comprar en euforia.
  - corta perdidas rapido (stoploss) y deja correr ganancias (trailing) -> arregla el
    defecto del 84% win-rate que igual perdia.
"""
from freqtrade.strategy import IStrategy
from pandas import DataFrame
import talib.abstract as ta
import freqtrade.vendor.qtpylib.indicators as qtpylib


class IsidroV1(IStrategy):
    timeframe = "1h"
    can_short = False

    # toma ganancias escalonado: 8% rapido, baja con el tiempo
    minimal_roi = {"0": 0.08, "360": 0.04, "720": 0.02, "1440": 0}
    stoploss = -0.06                      # corta perdidas en -6%

    trailing_stop = True
    trailing_stop_positive = 0.02         # una vez en +4%, asegura dejando 2% de colchon
    trailing_stop_positive_offset = 0.04
    trailing_only_offset_is_reached = True

    process_only_new_candles = True
    startup_candle_count = 200

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema200"] = ta.EMA(dataframe, timeperiod=200)
        dataframe["ema50"] = ta.EMA(dataframe, timeperiod=50)
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (dataframe["close"] > dataframe["ema200"])      # tendencia de fondo alcista
            & (dataframe["close"] > dataframe["ema50"])     # impulso de corto alcista
            & (qtpylib.crossed_above(dataframe["rsi"], 35)) # rebote desde sobreventa
            & (dataframe["volume"] > 0),
            "enter_long",
        ] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (qtpylib.crossed_below(dataframe["rsi"], 70)),  # se enfria desde sobrecompra
            "exit_long",
        ] = 1
        return dataframe


class IsidroV2(IsidroV1):
    """Mas activa: afloja el filtro (solo EMA200 de fondo, RSI cruza 40) para entrar mas
    seguido, manteniendo la misma gestion de riesgo. Mide el tradeoff actividad vs riesgo."""

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (dataframe["close"] > dataframe["ema200"])      # solo tendencia de fondo
            & (qtpylib.crossed_above(dataframe["rsi"], 40)) # entra antes
            & (dataframe["volume"] > 0),
            "enter_long",
        ] = 1
        return dataframe
