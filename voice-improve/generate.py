import asyncio, ssl, os, subprocess, json, sys
import edge_tts

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(OUT, exist_ok=True)
LINES = [
 "ليش معدتك ما بتهضم حالها؟ السر طبقة مُخاط لزجة بتحمي جدار المعدة من الحَمْض والبِبْسين.",
 "أم سامر، المُسكِّنات ممكن تضعف البروستاغلاندينات، فبيقل تدفق الدم للكِلية وبتتعب.",
 "عشرين تمرة قبل التمرين؟ يا زقزوق، هيك صارت وليمة سُكَّر، مو طاقة!",
]
# (label, [(voice,rate,pitch) x3 roles narrator/doctor/playful])
VARIANTS = [
 ("01-current-salma-hamed-plus40", [("ar-SA-HamedNeural","+40%","+0Hz"),("ar-SA-HamedNeural","+40%","+0Hz"),("ar-EG-SalmaNeural","+40%","+0Hz")]),
 ("02-hamed-calm20-shakir-playful", [("ar-SA-HamedNeural","+20%","-2Hz"),("ar-SA-HamedNeural","+20%","-2Hz"),("ar-EG-ShakirNeural","+30%","+10Hz")]),
 ("03-salma25-hamed25-shakir", [("ar-EG-SalmaNeural","+25%","+0Hz"),("ar-SA-HamedNeural","+25%","+0Hz"),("ar-EG-ShakirNeural","+35%","+15Hz")]),
 ("04-shakir-chef-hamdan-playful", [("ar-EG-ShakirNeural","+20%","-5Hz"),("ar-EG-ShakirNeural","+20%","-5Hz"),("ar-AE-HamdanNeural","+35%","+12Hz")]),
 ("05-zariyah-hamed-layla", [("ar-SA-ZariyahNeural","+25%","+0Hz"),("ar-SA-HamedNeural","+20%","-2Hz"),("ar-LB-LaylaNeural","+35%","+10Hz")]),
 ("06-fatima-hamdan-shakir", [("ar-AE-FatimaNeural","+25%","+0Hz"),("ar-AE-HamdanNeural","+20%","-2Hz"),("ar-EG-ShakirNeural","+40%","+20Hz")]),
]
async def synth(text, voice, rate, pitch, path):
    for a in range(3):
        try:
            c = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            await c.save(path)
            if os.path.getsize(path) > 1000: return True
        except Exception as e:
            print("retry", voice, e); await asyncio.sleep(2)
    return False

async def main():
    try:
        vs = await edge_tts.list_voices()
        ar = sorted(v['ShortName'] for v in vs if v['Locale'].startswith('ar-'))
        print("AR VOICES:", ar)
        open(os.path.join(OUT,"available-ar-voices.txt"),"w").write("\n".join(ar))
    except Exception as e:
        print("list_voices failed", e)
    meta=[]
    for label, roles in VARIANTS:
        parts=[]
        ok=True
        for i,(voice,rate,pitch) in enumerate(roles):
            p=os.path.join(OUT,f".{label}-{i}.mp3")
            if not await synth(LINES[i], voice, rate, pitch, p):
                print("FAILED",label,voice); ok=False; break
            parts.append(p)
        if not ok: continue
        out=os.path.join(OUT,label+".mp3")
        inputs=[]; labels=[]
        for i,p in enumerate(parts):
            inputs+=["-i",p]; labels.append(f"[{i}:a]")
            if i<2:
                inputs+=["-f","lavfi","-t","0.30","-i","anullsrc=r=24000:cl=mono"]; labels.append(f"[{len(labels)+1}:a]") if False else None
        # simpler: build via concat demuxer with silence file
        sil=os.path.join(OUT,".sil.mp3")
        subprocess.check_call(["ffmpeg","-y","-loglevel","error","-f","lavfi","-t","0.30","-i","anullsrc=r=24000:cl=mono","-c:a","libmp3lame",sil])
        lst=os.path.join(OUT,".list.txt")
        with open(lst,"w") as f:
            for i,p in enumerate(parts):
                f.write(f"file '{p}'\n")
                if i<2: f.write(f"file '{sil}'\n")
        subprocess.check_call(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",lst,
            "-af","loudnorm=I=-16:TP=-3:LRA=11","-c:a","libmp3lame","-b:a","128k",out])
        dur=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",out]))
        print(label, round(dur,2),"s")
        meta.append({"label":label,"duration":round(dur,2),"roles":roles})
    # combined with 1.0s gaps
    sil=os.path.join(OUT,".sil1.mp3")
    subprocess.check_call(["ffmpeg","-y","-loglevel","error","-f","lavfi","-t","1.0","-i","anullsrc=r=24000:cl=mono","-c:a","libmp3lame",sil])
    lst=os.path.join(OUT,".list.txt")
    with open(lst,"w") as f:
        for i,m in enumerate(meta):
            f.write(f"file '{os.path.join(OUT,m['label']+'.mp3')}'\n")
            if i<len(meta)-1: f.write(f"file '{sil}'\n")
    subprocess.check_call(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",lst,"-c:a","libmp3lame","-b:a","128k",os.path.join(OUT,"00-combined-comparison.mp3")])
    json.dump({"lines":LINES,"variants":meta}, open(os.path.join(OUT,"variants.json"),"w"), ensure_ascii=False, indent=1)
    for f in os.listdir(OUT):
        if f.startswith("."): os.remove(os.path.join(OUT,f))
asyncio.run(main())
