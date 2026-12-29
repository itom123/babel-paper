using System;
using System.IO;
using System.Drawing;
using System.Collections.Generic;
using System.Text;
using Microsoft.Ink;

class LocalInk {
    [STAThread]
    static int Main() {
        var ids = new Dictionary<string,int> { {"zh-Hans",2052},{"zh-Hant",1028},{"ja",1041},{"ko",1042},{"en",2057},{"de",1031} };
        var engines = new Dictionary<string,Recognizer>();
        var recognizers = new Recognizers();
        foreach (Recognizer engine in recognizers) {
            if (engine.Languages == null) continue;
            foreach (var pair in ids) {
                if (Array.IndexOf(engine.Languages,(short)pair.Value) >= 0) engines[pair.Key] = engine;
            }
        }
        using (var input = new BinaryReader(Console.OpenStandardInput()))
        using (var output = new BinaryWriter(Console.OpenStandardOutput())) {
            while (true) {
                int count;
                try { count = input.ReadInt32(); } catch (EndOfStreamException) { break; }
                if (count < 1 || count > 5000) return 4;
                using (var ink = new Ink()) {
                    int remaining = 150000;
                    for (int i=0;i<count;i++) {
                        int size = input.ReadInt32();
                        if (size<1 || size>remaining) return 5;
                        remaining -= size;
                        var points = new Point[size];
                        for (int j=0;j<size;j++) points[j]=new Point(input.ReadInt32(),input.ReadInt32());
                        ink.CreateStroke(points);
                    }
                    var langs = input.ReadString().Split(',');
                    foreach (var lang in langs) {
                        if (!engines.ContainsKey(lang)) return 3;
                        string result = null;
                        try {
                            using (var context = engines[lang].CreateRecognizerContext()) {
                                context.Strokes=ink.Strokes;
                                RecognitionStatus status;
                                var report=context.Recognize(out status);
                                if (status == RecognitionStatus.NoError && report != null) result=report.TopString;
                            }
                        } catch (System.Runtime.InteropServices.COMException) {}
                        if (result == null) output.Write(-1);
                        else {
                            var text=Encoding.UTF8.GetBytes(result);
                            output.Write(text.Length);
                            output.Write(text);
                        }
                    }
                    output.Flush();
                }
            }
        }
        return 0;
    }
}
