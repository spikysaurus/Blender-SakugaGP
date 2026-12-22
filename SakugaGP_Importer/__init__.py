bl_info={"name":"SakugaGP - Importer","author":"Sadewoo (updated)","version":(0,0,3),"blender":(5,0,0),
"location":"View3D > Sidebar > SakugaGP > Importer","description":"Import image as mesh/ref via clipboard (X11/Wayland/Windows/macOS)","category":"Import-Export"}

import bpy, os, sys, time, uuid, tempfile, subprocess, importlib.util, urllib.parse, platform, shutil
from bpy.props import EnumProperty, StringProperty
from bpy.types import Operator, Panel

# ---------- Utilities ----------
def normalize_path(p):
    if not p: return ""
    p=str(p).strip()
    if p.startswith("file://"):
        u=urllib.parse.unquote(p[7:])
        if "localhost/" in u: u=u.split("localhost/",1)[1]
        if not u.startswith("/"): u="/"+u
        p=u
    p=p.replace("\\","/")
    return os.path.normpath(p) if os.path.isabs(p) else ""

def has_pil(): return importlib.util.find_spec("PIL") is not None

def _tmp_png(tag):
    return os.path.join(tempfile.gettempdir(), f"{tag}_{int(time.time())}_{uuid.uuid4().hex[:6]}.png")

def _run_bytes(cmd):
    try:
        d=subprocess.check_output(cmd, stderr=subprocess.DEVNULL)
        return d if d else None
    except Exception:
        return None

def _clipboard_image_to_png(path_out, backend_hint="auto"):
    sysname=platform.system().lower()

    if backend_hint in ("auto","pil") and has_pil():
        try:
            from PIL import ImageGrab
            img=ImageGrab.grabclipboard()
            if img:
                img.save(path_out,"PNG")
                return True
        except Exception:
            pass

    if sysname=="linux":
        if backend_hint in ("auto","wl"):
            d=_run_bytes(["wl-paste","-n","-t","image/png"])
            if d: open(path_out,"wb").write(d); return True
        if backend_hint in ("auto","xclip"):
            d=_run_bytes(["xclip","-selection","clipboard","-t","image/png","-o"])
            if d: open(path_out,"wb").write(d); return True
        if backend_hint in ("auto","copyq"):
            d=_run_bytes(["copyq","read","image/png"])
            if d: open(path_out,"wb").write(d); return True
        if backend_hint in ("auto","xsel"):
            d=_run_bytes(["xsel","--clipboard","--output"])
            if d and len(d)>16: open(path_out,"wb").write(d); return True

    if sysname=="windows" and backend_hint in ("auto","winps"):
        ps=r"""
        Add-Type -AssemblyName System.Windows.Forms | Out-Null;
        $img=[System.Windows.Forms.Clipboard]::GetImage();
        if($img -eq $null){ exit 2 }
        $path=$env:OUTPATH;
        $codec=[System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | ? {$_.MimeType -eq 'image/png'};
        $ep=New-Object System.Drawing.Imaging.EncoderParameters(1);
        $ep.Param[0]=New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::ColorDepth,8);
        $img.Save($path,$codec,$ep);
        exit 0
        """
        env=dict(os.environ); env["OUTPATH"]=path_out
        try:
            r=subprocess.run(["powershell","-NoProfile","-NonInteractive","-Command",ps],
                             env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return r.returncode==0 and os.path.exists(path_out) and os.path.getsize(path_out)>0
        except Exception:
            pass

    if sysname=="darwin" and backend_hint in ("auto","mac"):
        try:
            tiff=path_out[:-4]+"_tmp.tiff"
            d=_run_bytes(["bash","-lc","pbpaste -Prefer tiff 2>/dev/null || pbpaste"])
            if d:
                open(tiff,"wb").write(d)
                if os.path.getsize(tiff)>0:
                    subprocess.check_call(["sips","-s","format","png",tiff,"--out",path_out],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    os.remove(tiff)
                    return os.path.exists(path_out) and os.path.getsize(path_out)>0
        except Exception:
            pass

    return False

def clip_img(backend="auto"):
    p=_tmp_png(backend)
    if _clipboard_image_to_png(p, backend_hint=backend) and os.path.exists(p) and os.path.getsize(p)>0:
        return normalize_path(p)
    return ""

def import_mesh_plane_from_path(img_path, s):
    bpy.ops.image.import_as_mesh_planes(
        files=[{"name":os.path.basename(img_path)}],
        directory=os.path.dirname(img_path),
        size_mode=s.sz, shader=s.sh, fill_mode=s.flm
    )

# ---------- Operators ----------
class OT_ClipM(Operator):
    bl_idname="view3d.clip_m"; bl_label="Mesh Plane"; bl_options={'UNDO'}
    def execute(self,ctx):
        s=ctx.scene.sett
        p=clip_img(s.backend)
        if not p: self.report({'WARNING'},"No img in clipboard"); return {'CANCELLED'}
        import_mesh_plane_from_path(p,s); return {'FINISHED'}

class OT_ClipR(Operator):
    bl_idname="view3d.clip_r"; bl_label="Reference"; bl_options={'UNDO'}
    def execute(self,ctx):
        s=ctx.scene.sett
        p=clip_img(s.backend)
        if not p: self.report({'WARNING'},"No img in clipboard"); return {'CANCELLED'}
        bpy.ops.object.empty_image_add(filepath=p, align='VIEW'); return {'FINISHED'}

class OT_Pil(Operator):
    bl_idname="view3d.install_pil"; bl_label="Install Pillow"; bl_options={'INTERNAL'}
    def execute(self,ctx):
        try:
            subprocess.check_call([sys.executable,"-m","pip","install","Pillow"])
            self.report({'INFO'},"Installed. Restart Blender if needed.")
        except Exception as e:
            self.report({'ERROR'},f"Fail: {e}"); return {'CANCELLED'}
        return {'FINISHED'}

# ---------- UI ----------
class Sett(bpy.types.PropertyGroup):
    sz: EnumProperty(name="Size", items=[('CAMERA',"Camera",""),('ABSOLUTE',"Absolute",""),('DPI',"DPI","")], default='CAMERA')
    sh: EnumProperty(name="Shader", items=[('SHADELESS',"Shadeless",""),('PRINCIPLED',"Principled",""),('EMISSION',"Emission","")], default='SHADELESS')
    flm: EnumProperty(name="Fill", items=[('FIT',"Fit",""),('FILL',"Fill","")], default='FIT')

    backend: EnumProperty(
        name="Clipboard backend",
        items=[('auto',"Auto",""),('pil',"Pillow",""),('wl',"Wayland: wl-paste",""),('xclip',"X11: xclip",""),
               ('xsel',"X11: xsel",""),('copyq',"copyq",""),('winps',"Windows: PowerShell",""),('mac',"macOS: pbpaste + sips","")],
        default='auto'
    )

class Mesh_Settings(Panel):
    bl_idname="wm.mesh_settings"; bl_space_type='VIEW_3D'; bl_region_type='WINDOW'; bl_label=""
    def draw(self,ctx):
        s=ctx.scene.sett
        b=self.layout.box()
        b.label(text="Mesh Import Settings", icon='IMAGE_DATA')
        b.prop(s,"sz"); b.prop(s,"sh"); b.prop(s,"flm")

class PT_Drop(Panel):
    bl_idname="PT_Drop"; bl_space_type='VIEW_3D'; bl_region_type='UI'; bl_category='SakugaGP'; bl_label="Importer"
    def draw(self,ctx):
        s=ctx.scene.sett
        b=self.layout.box()
        r=b.row(align=True); r.label(text="Clipboard", icon='PASTEDOWN'); r.prop(s,"backend", text="")
        # layout kept, but "After Drop" setting removed (drag/drop removed)
        if has_pil():
            col=b.column(align=True)
            row=col.row(align=True)
            row.operator("view3d.clip_m", icon='MESH_PLANE')
            row.popover('wm.mesh_settings', text='', icon='PREFERENCES')
            col.operator("view3d.clip_r", icon='FILE_IMAGE')
        else:
            b.label(text="Pillow ❌ (optional)", icon='ERROR')
            b.operator("view3d.clip_m", icon='MESH_PLANE')

# ---------- Register ----------
cls=(Sett,Mesh_Settings,OT_ClipM,OT_ClipR,OT_Pil,PT_Drop)

def register():
    for c in cls: bpy.utils.register_class(c)
    bpy.types.Scene.sett=bpy.props.PointerProperty(type=Sett)

def unregister():
    if hasattr(bpy.types.Scene,"sett"): del bpy.types.Scene.sett
    for c in reversed(cls): bpy.utils.unregister_class(c)

if __name__=="__main__": register()
