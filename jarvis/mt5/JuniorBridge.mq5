//+------------------------------------------------------------------+
//| JuniorBridge.mq5 - lets AAT Junior work on this chart            |
//| Changes the chart's symbol/timeframe, draws Junior's analysis    |
//| (levels, zones, entry/SL/TP) and saves chart pictures.           |
//| It contains NO trading functions: it can never open, close or    |
//| change an order.                                                 |
//+------------------------------------------------------------------+
#property copyright "AAT Junior"
#property version   "1.00"
#property description "AAT Junior's chart helper: switches symbol/timeframe, draws analysis, takes chart pictures. Never trades."

input int PollMs = 250;

string DIR        = "aat_junior\\";
string CMD_FILE   = "aat_junior\\cmd.txt";
string REPLY_FILE = "aat_junior\\reply.txt";
string HELLO_FILE = "aat_junior\\bridge.txt";
string PREFIX     = "JR_";
uint   g_last_hello = 0;

int OnInit()
  {
   EventSetMillisecondTimer(PollMs);
   WriteHello();
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTick() {}

string PeriodName(ENUM_TIMEFRAMES p)
  {
   switch(p)
     {
      case PERIOD_M1:  return "M1";
      case PERIOD_M5:  return "M5";
      case PERIOD_M15: return "M15";
      case PERIOD_M30: return "M30";
      case PERIOD_H1:  return "H1";
      case PERIOD_H4:  return "H4";
      case PERIOD_D1:  return "D1";
      case PERIOD_W1:  return "W1";
      case PERIOD_MN1: return "MN1";
     }
   return EnumToString(p);
  }

ENUM_TIMEFRAMES ParsePeriod(string s)
  {
   StringToUpper(s);
   if(s == "M1")  return PERIOD_M1;
   if(s == "M5")  return PERIOD_M5;
   if(s == "M15") return PERIOD_M15;
   if(s == "M30") return PERIOD_M30;
   if(s == "H1")  return PERIOD_H1;
   if(s == "H4")  return PERIOD_H4;
   if(s == "D1")  return PERIOD_D1;
   if(s == "W1")  return PERIOD_W1;
   if(s == "MN1") return PERIOD_MN1;
   return PERIOD_CURRENT;
  }

void WriteHello()
  {
   int h = FileOpen(HELLO_FILE, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(h == INVALID_HANDLE)
      return;
   FileWriteString(h, "symbol=" + _Symbol + "\r\n");
   FileWriteString(h, "period=" + PeriodName(_Period) + "\r\n");
   FileWriteString(h, "chart=" + IntegerToString(ChartID()) + "\r\n");
   FileWriteString(h, "data=" + TerminalInfoString(TERMINAL_DATA_PATH) + "\r\n");
   FileClose(h);
   g_last_hello = GetTickCount();
  }

void Reply(string id, string text)
  {
   int h = FileOpen(REPLY_FILE, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI);
   if(h == INVALID_HANDLE)
      return;
   FileWriteString(h, id + "|" + text);
   FileClose(h);
  }

color Col(string s)
  {
   if(s == "")
      return clrSilver;
   return StringToColor(s);
  }

void Style(string name, color c, int width, ENUM_LINE_STYLE st, string tip)
  {
   ObjectSetInteger(0, name, OBJPROP_COLOR, c);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, width);
   ObjectSetInteger(0, name, OBJPROP_STYLE, st);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, true);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, false);
   ObjectSetString(0, name, OBJPROP_TOOLTIP, tip);
   ObjectSetString(0, name, OBJPROP_TEXT, tip);
  }

void Label(string name, datetime t, double p, color c, string text)
  {
   string n = name + "_t";
   ObjectDelete(0, n);
   if(text == "")
      return;
   if(ObjectCreate(0, n, OBJ_TEXT, 0, t, p))
     {
      ObjectSetString(0, n, OBJPROP_TEXT, text);
      ObjectSetInteger(0, n, OBJPROP_COLOR, c);
      ObjectSetInteger(0, n, OBJPROP_FONTSIZE, 8);
      ObjectSetString(0, n, OBJPROP_FONT, "Segoe UI");
      ObjectSetInteger(0, n, OBJPROP_ANCHOR, ANCHOR_LEFT_LOWER);
      ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
     }
  }

// one command line: kind|args...  ->  "" on success, or an error
string Run(string &f[], int n)
  {
   string kind = f[0];
   if(kind == "chart")
     {
      string sym = (n > 1 && f[1] != "") ? f[1] : _Symbol;
      ENUM_TIMEFRAMES tf = (n > 2 && f[2] != "") ? ParsePeriod(f[2]) : (ENUM_TIMEFRAMES)_Period;
      if(!SymbolSelect(sym, true))
         return "no symbol " + sym;
      if(!ChartSetSymbolPeriod(0, sym, tf))
         return "chart change failed (" + IntegerToString(GetLastError()) + ")";
      return "";
     }
   if(kind == "clear")
     {
      ObjectsDeleteAll(0, PREFIX);
      ChartRedraw(0);
      return "";
     }
   string name = (n > 1) ? PREFIX + f[1] : PREFIX + "x";
   datetime last = iTime(_Symbol, _Period, 0);
   if(kind == "hline" && n >= 6)
     {
      double p = StringToDouble(f[2]);
      ObjectDelete(0, name);
      if(!ObjectCreate(0, name, OBJ_HLINE, 0, 0, p))
         return "hline failed";
      Style(name, Col(f[3]), (int)StringToInteger(f[4]), STYLE_SOLID, f[5]);
      if(StringToInteger(f[4]) <= 1)
         ObjectSetInteger(0, name, OBJPROP_STYLE, STYLE_DASH);
      Label(name, last, p, Col(f[3]), f[5]);
      return "";
     }
   if((kind == "rect" || kind == "trend") && n >= 8)
     {
      datetime t1 = (datetime)StringToInteger(f[2]);
      double   p1 = StringToDouble(f[3]);
      datetime t2 = (datetime)StringToInteger(f[4]);
      double   p2 = StringToDouble(f[5]);
      ObjectDelete(0, name);
      if(!ObjectCreate(0, name, kind == "rect" ? OBJ_RECTANGLE : OBJ_TREND, 0, t1, p1, t2, p2))
         return kind + " failed";
      Style(name, Col(f[6]), kind == "rect" ? 1 : 2, STYLE_SOLID, f[7]);
      if(kind == "rect")
        {
         ObjectSetInteger(0, name, OBJPROP_FILL, true);
         ObjectSetInteger(0, name, OBJPROP_BACK, true);
         Label(name, t1, MathMax(p1, p2), Col(f[6]), f[7]);
        }
      else
         ObjectSetInteger(0, name, OBJPROP_RAY_RIGHT, false);
      return "";
     }
   if(kind == "text" && n >= 6)
     {
      Label(name, (datetime)StringToInteger(f[2]), StringToDouble(f[3]), Col(f[4]), f[5]);
      return "";
     }
   if(kind == "shot" && n >= 4)
     {
      ChartRedraw(0);
      if(!ChartScreenShot(0, f[1], (int)StringToInteger(f[2]), (int)StringToInteger(f[3]), ALIGN_RIGHT))
         return "picture failed (" + IntegerToString(GetLastError()) + ")";
      return "";
     }
   return "unknown command " + kind;
  }

void OnTimer()
  {
   if(GetTickCount() - g_last_hello > 2000)
      WriteHello();
   if(!FileIsExist(CMD_FILE, FILE_COMMON))
      return;
   int h = FileOpen(CMD_FILE, FILE_READ | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ);
   if(h == INVALID_HANDLE)
      return;
   string lines[];
   int count = 0;
   while(!FileIsEnding(h))
     {
      string l = FileReadString(h);
      if(StringLen(l) == 0)
         continue;
      ArrayResize(lines, count + 1);
      lines[count++] = l;
     }
   FileClose(h);
   FileDelete(CMD_FILE, FILE_COMMON);
   string id = "", errors = "";
   int done = 0;
   for(int i = 0; i < count; i++)
     {
      string f[];
      int n = StringSplit(lines[i], '|', f);
      if(n < 1)
         continue;
      if(f[0] == "id")
        {
         if(n > 1)
            id = f[1];
         continue;
        }
      string err = Run(f, n);
      if(err == "")
         done++;
      else
         errors += err + "; ";
     }
   ChartRedraw(0);
   Reply(id, errors == "" ? "ok " + IntegerToString(done) : "done " + IntegerToString(done) + ", problems: " + errors);
   WriteHello();
  }
//+------------------------------------------------------------------+
