"""Narrow, opt-in folio recovery from consistently typed user feedback."""

import statistics

from . import models

def learned_footer_candidates(image, user_model, y_offset):
    """Propose learned plain-paper footer text without absorbing nearby art."""
    from . import autonomous as a

    np, cv2 = models.np, models.cv2
    width, height = image.size
    examples = user_model.get("examples") or []
    usable = [e for e in examples
              if e.get("action") == "number" and len(e.get("digits", "")) in (2, 3, 4)
              and 0.90 < e.get("centerYRatio", 0) < .985
              and min(e.get("centerXRatio", 0), 1-e.get("centerXRatio", 0)) > .045
              and min(e.get("centerXRatio", 0), 1-e.get("centerXRatio", 0)) < .23
              and 0.005 < e.get("heightRatio", 0) < .034
              and e.get("sourceSize", [0, 0])[0] < e.get("sourceSize", [0, 0])[1]]
    if len(usable) < 6 or len(set(user_model.get("positiveLabels") or [])) < 8:
        return []
    # Fold odd/even positions together. For a spread, compute the outer
    # offset from one leaf, not from the full scan width.
    med = statistics.median
    ys = [e["centerYRatio"] for e in usable]
    edges = [min(e["centerXRatio"], 1-e["centerXRatio"]) for e in usable]
    hh = [e["heightRatio"] for e in usable]
    if max(ys)-min(ys) > .035 or max(edges)-min(edges) > .07 or max(hh)/min(hh) > 1.65:
        return []
    glyph_h=med(hh)*height
    wide = width > height*1.10
    face_w = width / (2 if wide else 1)
    native_edge = med(edges)*face_w
    allowed_edge = max(0.029*face_w, (max(edges)-min(edges))*face_w)
    low = max(y_offset, int(min(ys)*height-glyph_h*1.45))
    high = min(height, int(max(ys)*height+glyph_h*1.45)+1)
    gray = np.asarray(image.convert("L"))
    # The ordinary OCR mixes many fonts. Keep a second shape bank made
    # only from the actual printed face this reader taught us.
    bank = user_model.get("learnedFooterMasks")
    if bank is None:
        bank, labels = [], []
        for ex in usable:
            ref = ex.get("referenceImage")
            if ref is None: continue
            mask = a._local_ocr_mask(ref, [0,0,ref.width,ref.height])
            glyphs = a._split_local_ocr_glyphs(mask) if mask is not None else []
            if len(glyphs)!=len(ex["digits"]): continue
            for glyph,digit in zip(glyphs,ex["digits"]):
                norm=a._normalize_local_ocr_glyph(glyph)
                if norm is not None:
                    bank.append((norm.ravel()>0).astype(np.float32)); labels.append(digit)
        if not bank or len(set(labels))<8:return []
        bank=(np.stack(bank), labels)
        user_model["learnedFooterMasks"]=bank
    shapes, labels=bank
    totals=shapes.sum(axis=1)
    out=[]
    for mid in (native_edge,width-native_edge):
        left=max(0,int(mid-allowed_edge-1.6*glyph_h))
        right=min(width,int(mid+allowed_edge+1.6*glyph_h)+1)
        roi=gray[low:high,left:right]
        if not roi.size or float(np.mean(roi>=225))<.38:continue
        mask=(roi<165).astype(np.uint8)
        dilated=cv2.dilate(mask,np.ones((1,max(2,round(glyph_h*.52))),np.uint8))
        _, groups, stats,_=cv2.connectedComponentsWithStats(dilated)
        for group,(x,y,w,h,area) in enumerate(stats[1:],1):
            if not (.73*glyph_h<=h<=1.24*glyph_h and .70*glyph_h<=w<=3.45*glyph_h and x>0 and y>0 and x+w<roi.shape[1] and y+h<roi.shape[0]):
                continue
            yp,xp=np.where((groups[y:y+h,x:x+w]==group)&(mask[y:y+h,x:x+w]>0))
            if not len(xp):continue
            X,Y,x2,y2=x+int(xp.min())+left,y+int(yp.min())+low,x+int(xp.max())+left+1,y+int(yp.max())+low+1
            if abs((X+x2)/2-mid)>allowed_edge or not min(ys)-.012 <=(Y+y2)/2/height<=max(ys)+.012:
                continue
            # One light pixel around the run keeps adjacent captions or rules out
            # of the exact removal rectangle, even when they are close by.
            box=[int(X-1), int(Y-1), int(x2+1), int(y2+1)]
            l,t,r,b=box
            rim=np.concatenate((gray[t,l:r],gray[b-1,l:r],gray[t:b,l],gray[t:b,r-1]))
            if float(np.mean(rim>=205))<.95:continue
            inside=gray[t:b,l:r]
            if float(np.mean(inside>=225))<.30:continue
            glyphs=a._split_local_ocr_glyphs((inside<175).astype(np.uint8)*255)
            if len(glyphs) not in (2,3,4):continue
            heights=[a._folio_glyph_ink_height(g) for g in glyphs]
            if min(heights)<.79*max(heights):continue
            text=[]; scores=[]
            for glyph in glyphs:
                norm=a._normalize_local_ocr_glyph(glyph)
                if norm is None:break
                n=(norm.ravel()>0).astype(np.float32)
                shifted=np.stack([np.roll(np.roll(norm>0,dy,axis=0),dx,axis=1).ravel() for dx in (-2,-1,0,1,2) for dy in (-1,0,1)]).astype(np.float32)
                sim=np.max(2*(shapes@shifted.T)/(totals[:,None]+n.sum()),axis=1)
                idx=int(np.argmax(sim))
                score=float(sim[idx])
                alternative=max((float(s) for s,d in zip(sim,labels) if d!=labels[idx]),default=0.)
                if score<.73 or score-alternative<.024:break
                text.append(labels[idx]); scores.append(score)
            if len(text)==len(glyphs) and text[0]!="0":
                out.append((box,"".join(text),min(scores)))
    # Ambiguous multiple runs on the same side are not safe to erase.
    return [
        item for item in out
        if sum((other[0][0] < width / 2) == (item[0][0] < width / 2) for other in out) == 1
    ]

def learned_plain_paper_box(image, box, user_model):
    """Allow a strictly bounded fill for an OCR read in this taught paper style."""
    if user_model.get("learnedFooterMasks") is None:
        return False
    l, t, r, b = box
    if not (0 < l < r < image.width and image.height * .90 < t < b < image.height):
        return False
    pixels = models.np.asarray(image.crop((l, t, r, b)).convert("L"))
    if min(pixels.shape) < 3:
        return False
    # For an already-confirmed OCR box, a bright paper background permits a
    # bounded fill; unlike the ordinary mask, this never expands onto art.
    return float(models.np.mean(pixels >= 225)) >= .30
