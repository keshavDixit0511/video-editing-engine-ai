"""Local editing decisions. Explicit user and reference choices take precedence."""
import re
import os
from pathlib import Path
from collections import Counter

# Typeface, caption motion, words per line group, shot multiplier, zoom multiplier, grade
PROFILES={
    "education": ("Segoe UI","lift",4,1.04,.85,"natural"),
    "business": ("Arial","fade",4,1.08,.65,"clean"),
    "finance": ("Segoe UI Black","focus",3,1,.75,"clean"),
    "motivation": ("Impact","pop",2,.82,1.2,"cinematic"),
    "podcast": ("Segoe UI","steady",4,1.25,.52,"natural"),
    "story": ("Georgia","fade",4,1.16,.68,"warm"),
    "personal": ("Segoe UI Black","lift",3,1,.9,"natural"),
    "technology": ("Arial Black","slide",3,.92,.88,"cool"),
    "product": ("Segoe UI","focus",3,1.12,.7,"vivid"),
    "documentary": ("Georgia","fade",4,1.25,.5,"muted"),
    "energy": ("Impact","bounce",2,.72,1.25,"bold"),
    "minimal": ("Segoe UI","steady",4,1.32,.4,"soft"),
}
# Subtle BGR corrections and contrast after reference matching.
GRADES={
    "natural":((0,0,0),1), "clean":((2,3,3),1.02), "warm":((-5,2,7),1.02),
    "cool":((8,3,-4),1.03), "vivid":((1,3,4),1.09), "muted":((2,1,0),.94),
    "cinematic":((4,-3,4),1.08), "bold":((-3,-2,2),1.12),
    "soft":((5,6,7),.93), "night":((4,-6,-7),1.05),
}
MOTIONS=("steady","fade","lift","slide","pop","bounce","focus","drift","spring","reveal")
FONT_DIR=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
FONT_FILES={"Segoe UI Black":"seguibl","Segoe UI":"segoeuib","Impact":"impact",
            "Arial":"arialbd","Arial Black":"ariblk","Nirmala UI":"NirmalaB","Georgia":"georgiab",
            "Calibri":"calibrib","Cambria":"cambriab","Candara":"Candarab","Comic Sans MS":"comicbd",
            "Consolas":"consolab","Constantia":"constanb","Corbel":"corbelb","Courier New":"courbd",
            "Ebrima":"ebrimabd","Gadugi":"gadugib","Palatino Linotype":"palab","Segoe Print":"segoeprb",
            "Segoe Script":"segoescb","Tahoma":"tahomabd","Times New Roman":"timesbd","Trebuchet MS":"trebucbd",
            "Verdana":"verdanab","Century Gothic":"GOTHICB","Agency FB":"AGENCYB","Rockwell":"ROCKB",
            "Garamond":"GARABD","Bodoni MT":"BOD_B","Arial Narrow":"ARIALNB"}
FONTS=tuple(k for i,(k,f) in enumerate(FONT_FILES.items()) if i<7 or (FONT_DIR/(f+".ttf")).is_file())
TERMS={
    "finance":"revenue rupees money savings salary profit loss investment tax stocks loan emi lakh",
    "education":"steps tutorial learn explain lesson example mistakes guide tips first second",
    "technology":"ai code software computer app laptop technology python api",
    "product":"unboxing review camera battery lens features design purchase",
    "podcast":"podcast guest episode interview audience question",
    "business":"brand business startup customers founder marketing company sales",
    "story":"remember story childhood happened yesterday journey",
    "motivation":"believe courage dreams discipline mindset success",
    "documentary":"history century historical ancient research evidence",
}


def choose(text,requested):
    if requested!="auto":
        return requested,"Selected manually."
    words=Counter(re.findall(r"\w+",text.casefold()))
    scores={name:sum(words[w] for w in terms.split()) for name,terms in TERMS.items()}
    best=max(scores,key=scores.get)
    if scores[best]<2:
        return "personal","No strong topic signal. Kept the base style."
    hits=[w for w in TERMS[best].split() if words[w]]
    return best,"Matched speech terms including "+", ".join(hits[:4])+"."


def direct(style,args,text,has_style):
    mode,why=choose(text,args.preset)
    face,motion,count,pace,zoom,grade=PROFILES[mode]
    apply=args.preset!="auto" or (not has_style and mode!="personal")
    if apply:
        style["shot"]=round(max(.85,min(8,style["shot"]*pace)),3)
        style["punch"]=round(min(.14,style["punch"]*zoom),4)
        style["words"]=count
        if args.look=="auto":
            style["typeface"]=face
        style["caption_motion"]=motion
        style["grade_name"]=grade
    if args.font!="auto":
        style["typeface"]=args.font
    if args.motion!="auto":
        style["caption_motion"]=args.motion
    if args.grade!="auto":
        style["grade_name"]=args.grade
    style["content_preset"]=mode
    return f"{mode.title()} / {why}"


def cue(text):
    """Read literal amounts and step markers. Never infer a value or trend."""
    match=re.search(r"(?i)\b(step|part|tip|mistake|rule)\s*#?\s*([1-9]\d?)\b",text)
    if match:
        return match[1].upper(), match[2]
    match=re.search(r"(?i)(USD|INR|\$|\u20b9)\s*(\d[\d,]*(?:\.\d+)?)\s*(lakh|crore|million|billion|k|m|b)?\b",text)
    if match and len(match[2])<=12:
        unit="USD" if match[1]=="$" else "INR" if match[1]=="\u20b9" else match[1].upper()
        return unit,match[2]+(" "+match[3].upper() if match[3] else "")
