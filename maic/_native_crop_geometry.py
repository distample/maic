"""Shared native page crop geometry for rendering and source overlays."""
from dataclasses import dataclass
from math import floor, ceil


@dataclass(frozen=True)
class NativeFrame:
    kind: str
    plan: object
    retained: tuple
    viewport: tuple
    content: tuple
    added: dict

    def crop_metadata(self):
        def box(coords):
            l,t,r,b=coords
            return dict(left=l,top=t,right=r-1,bottom=b-1)
        return dict(kind=self.kind, source_crop=box(self.retained),
                    content_crop=box(self.content), viewport=box(self.viewport),
                    added=self.added)


def plan_native_frame(image, canvas, margin_pct, *, crop, manual_box=None, has_custom_crop=False,
                      no_padding=False, stretch=False, has_custom_split=False,
                      has_extra_margin=False, has_edits=False, borders_color="none", upscale=True):
    """Select the same conservative specialized frame used by the page builder."""
    if (not canvas or no_padding or stretch or has_custom_split or has_extra_margin or has_edits
            or str(borders_color or "none").strip().lower() in {"white","black"}):
        return None
    w,h=image.size
    if not (upscale or w>=canvas[0] or h>=canvas[1]):
        return None
    from ._frame_center import plan_corner_frame
    from ._sloped_frame import plan_edge_anchored_frame, plan_sloped_frame, plan_terminal_screen_frame

    if (crop or has_custom_crop) and (not has_custom_crop or (manual_box is not None
            and max(manual_box[0],manual_box[1],w-manual_box[2],h-manual_box[3])<=3)):
        plan=plan_edge_anchored_frame(image,canvas)
        if plan is not None:
            tl,tr=plan.edge,plan.trim_opposite
            width=w-tl-tr
            source_width=canvas[0]*h/canvas[1]
            shift=round((source_width-plan.left-plan.right)/2)
            viewport=(tl-shift,0,tl-shift+round(source_width),h)
            retained=(tl,0,w-tr,h)
            if plan.side=="right":
                retained=_flip(retained,w)
                viewport=_flip(viewport,w)
            return _frame("anchored",plan,retained,viewport,canvas,h,0)
    if not crop or has_custom_crop:
        return None
    plan=plan_terminal_screen_frame(image,canvas,margin_pct)
    kind="terminal"
    if plan is None:
        plan=plan_sloped_frame(image,canvas,margin_pct)
        kind="sloped"
    if plan is not None:
        l,t,r,b=plan.box
        lt,rt=plan.trim
        viewport=(l+lt,t,r+lt,b)
        retained=(max(l,0)+lt,t,min(r,w-lt-rt)+lt,b)
        # Terminal pages work in a left-facing orientation; sloped pages
        # use the opposite canonical orientation.
        if (kind=="terminal" and plan.side=="right") or (kind=="sloped" and plan.side=="left"):
            viewport=_flip(viewport,w)
            retained=_flip(retained,w)
        return _frame(kind,plan,retained,viewport,canvas,h,margin_pct)
    plan=plan_corner_frame(image,canvas,margin_pct)
    if plan is not None:
        (l,t,r,b), ow,oh,x=plan
        retained=(floor(l*w),floor(t*h),ceil(r*w),ceil(b*h))
        vp=retained
        if x is not None:
            ch=canvas[1]; cw=canvas[0]
            vp=(floor(retained[0]-x*(retained[2]-retained[0])/ow),
                floor(retained[1]-(ch-oh)*(retained[3]-retained[1])/oh),
                ceil(retained[2]+(cw-x-ow)*(retained[2]-retained[0])/ow),retained[3])
        return _frame("corner",plan,retained,vp,canvas,h,margin_pct)
    return None


def _flip(box,w):
    l,t,r,b=box
    return (w-r,t,w-l,b)


def _frame(kind,plan,retained,viewport,canvas,source_height,pct):
    l,t,r,b=retained
    vl,vt,vr,vb=viewport
    sx,sy=canvas[0]/(vr-vl),canvas[1]/(vb-vt)
    added=dict(left=round(max(0,l-vl)*sx),right=round(max(0,vr-r)*sx),
               top=round(max(0,t-vt)*sy),bottom=round(max(0,vb-b)*sy))
    pad=round((vb-vt)*pct/100)
    content=(l,t+pad if t>0 else t,r,b-pad if b<source_height else b)
    return NativeFrame(kind,plan,retained,viewport,content,added)
