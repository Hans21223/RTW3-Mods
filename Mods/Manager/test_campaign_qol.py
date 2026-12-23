"""Native prompt stack contracts and AI procurement gates, no game writes."""
from pathlib import Path
import struct
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE/"vendor"),str(HERE.parent/"CampaignOverhaul")]
from unicorn import Uc,UC_ARCH_X86,UC_MODE_32,UC_HOOK_CODE
from unicorn.x86_const import *
import campaign_qol as qol
import modern_research as audit


class QoLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob=(HERE/"native-designer-inspection.text.bin").read_bytes()
        cls.info=qol.discover(cls.blob,0x301000)

    def vm(self):
        m=Uc(UC_ARCH_X86,UC_MODE_32)
        m.mem_map(0x300000,0x800000);m.mem_map(0x1200000,0x20000);m.mem_map(0x1300000,0x100000);m.mem_map(0x1500000,0x10000)
        return m

    def begin(self,m,day=10000,player=False):
        main,nation,owner=0x1301000,0x1306000,0x130a000
        m.mem_write(main+self.info["player_field"],struct.pack("<I",owner))
        m.mem_write(self.info["clock"],struct.pack("<d",day))
        for reg,value in ((UC_X86_REG_EAX,main),(UC_X86_REG_EDX,owner if player else nation),
                          (UC_X86_REG_ECX,3),(UC_X86_REG_ESP,0x1508000),(UC_X86_REG_EBP,0x1509000),
                          (UC_X86_REG_EFLAGS,0x247)):
            m.reg_write(reg,value)
        m.mem_write(0x1508000,struct.pack("<II",0x120f000,0))
        return main,nation,owner

    def execute(self,m,code,*ends):
        hook=m.hook_add(UC_HOOK_CODE,lambda vm,address,size,_:vm.emu_stop() if address in ends else None)
        try:m.emu_start(code,0,count=200000)
        finally:m.hook_del(hook)
        self.assertIn(m.reg_read(UC_X86_REG_EIP),ends)
        return m.reg_read(UC_X86_REG_EIP)

    def test_procurement_not_four_times_per_month_and_player_unaffected(self):
        m=self.vm();state=0x1300000
        m.mem_write(0x1200000,qol.monthly_thunk(0x1200000,state,self.info))
        for day,allowed in ((10000,True),(10007,False),(10014,False),(10021,False),(10028,True),(9990,True)):
            self.begin(m,day)
            end=self.execute(m,0x1200000,self.info["monthly"]+8,0x120f000)
            self.assertEqual(end==self.info["monthly"]+8,allowed)
        self.begin(m,10001,True)
        self.assertEqual(self.execute(m,0x1200000,self.info["monthly"]+8,0x120f000),self.info["monthly"]+8)

    def test_fleet_project_and_debt_caps_without_deleting_or_limiting_player(self):
        for active,projects,funds,player,initial,blocked in ((399,23,1000,False,False,False),(400,0,1000,False,False,True),
                (100,24,1000,False,False,True),(2,0,-1,False,False,True),(401,25,-1,True,False,False),
                (401,25,-1,False,True,False)):
            m=self.vm();main,nation,owner=self.begin(m,player=player);f=self.info["ship"]
            chosen=owner if player else nation
            if initial: m.mem_write(0x1508000,struct.pack("<I",self.info["initial"]+100))
            m.mem_write(chosen+self.info["funds"],struct.pack("<i",funds))
            m.mem_write(self.info["year_slot"],struct.pack("<I",0x1300500));m.mem_write(0x1300500,struct.pack("<I",1935))
            m.mem_write(chosen+self.info["ship_list"],struct.pack("<I",0x130c000))
            m.mem_write(0x130c004,struct.pack("<II",0x130d000,active+10))
            for i in range(active+10):
                pointer=0x1310000+i*0x200
                m.mem_write(0x130d000+i*4,struct.pack("<I",pointer))
                for key,value in dict(RepairTime=100 if i>=active else 0,Cost=1000,BuildProgress=100 if i<projects else 1000,
                                      MonthlyCost=100,YearBuilt=1936 if i<projects else 1934).items():
                    m.mem_write(pointer+f[key],struct.pack("<I",value))
            before=bytes(m.mem_read(0x1306000,0x90000))
            m.mem_write(0x1200000,qol.build_thunk(0x1200000,0x1300000,self.info))
            end=self.execute(m,0x1200000,self.info["build"]+5,0x120f000)
            self.assertEqual(end==0x120f000,blocked)
            self.assertEqual(bytes(m.mem_read(0x1306000,0x90000)),before)
            if blocked:
                self.assertEqual(m.reg_read(UC_X86_REG_EAX),0)
                self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508008)

    def test_name_fallback_assigns_the_native_default_and_cleans_argument(self):
        m=self.vm();self.begin(m)
        m.mem_write(self.info["string_assign"],bytes.fromhex("8910c3"))
        m.mem_write(0x1200000,qol.name_thunk(0x1200000,self.info))
        m.mem_write(0x1508000,struct.pack("<II",0x120f000,0x1300100))
        m.reg_write(UC_X86_REG_ECX,0x1300200)
        self.execute(m,0x1200000,0x120f000)
        self.assertEqual(int.from_bytes(m.mem_read(0x1300100,4),"little"),0x1300200)
        self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508008)

    def test_docks_can_be_built_up_to_the_new_limit(self):
        plan=next(p for p in self.info["static_patches"] if "Docks" in p["label"])
        self.assertEqual((plan["address"],plan["original"]),(0x72b26e,"81be1d010000905f0100"))
        self.assertEqual(plan["replacement"],"81be1d010000"+struct.pack("<I",200000).hex())

    def test_only_specific_strike_confirmation_uses_no_and_cleans_help_argument(self):
        m=self.vm();self.begin(m)
        plan=self.info["static_patches"][0];at=plan["address"]
        m.mem_write(at,bytes.fromhex(plan["replacement"]));m.mem_write(0x1508000,struct.pack("<I",0))
        self.execute(m,at,at+8)
        self.assertEqual(m.reg_read(UC_X86_REG_EAX),7)
        self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508004)
        self.assertFalse(m.reg_read(UC_X86_REG_EFLAGS)&0x40)

    def test_designer_wheel_steps_the_box_under_the_pointer(self):
        i=self.info;handler,stop=0x1200000,0x120f000
        form,box,child,plain,handled,sp,point=0x1301000,0x1302000,0x1302400,0x1303000,0x1304000,0x1508000,0x1306000
        combo,other,items,button,inner,stub=0x1307000,0x1307400,0x1307800,0x1308000,0x1308400,0x1309000
        typed,bare=0x1307a00,0x1307c00                   # the form's Ship type list; a list without OnChange
        def run(control,delta,shift=0,value=100,increment=5,index=3,count=6,owner=form):
            m=self.vm();m.mem_write(handler,qol.wheel_handler(handler,i))
            m.mem_write(box,struct.pack("<I",i["spin_vmt"]));m.mem_write(box+i["increment"],struct.pack("<i",increment))
            child_vmt,plain_vmt,combo_vmt,items_vmt=0x1305100,0x1305200,0x1305400,0x1305800   # a TSpinEdit subclass; others
            m.mem_write(child,struct.pack("<I",child_vmt));m.mem_write(child+i["increment"],struct.pack("<i",increment))
            m.mem_write(child_vmt-0x30,struct.pack("<I",0x1305300));m.mem_write(0x1305300,struct.pack("<I",i["spin_vmt"]))
            m.mem_write(plain,struct.pack("<I",plain_vmt));m.mem_write(plain_vmt-0x30,struct.pack("<I",0))
            for listed,change in ((combo,stub+0x50),(other,stub+0x50),(typed,stub+0x50),(bare,0)):
                m.mem_write(listed,struct.pack("<I",i["combo_vmt"]));m.mem_write(listed+i["combo_items"],struct.pack("<I",items))
                m.mem_write(listed+i["combo_change"],struct.pack("<II",change,form if change else 0))
            m.mem_write(form+i["ship_type"],struct.pack("<I",typed));m.mem_write(form+i["nation"],struct.pack("<I",0x1307e00))
            m.mem_write(i["combo_vmt"]+i["get_index"],struct.pack("<I",stub));m.mem_write(i["combo_vmt"]+i["set_index"],struct.pack("<I",stub+0x10))
            m.mem_write(items,struct.pack("<I",items_vmt));m.mem_write(items_vmt+i["count_slot"],struct.pack("<I",stub+0x20))
            for b in (button,inner):m.mem_write(b,struct.pack("<I",i["button_vmt"]))
            m.mem_write(button+i["up_click"],struct.pack("<II",stub+0x30,form));m.mem_write(button+i["down_click"],struct.pack("<II",stub+0x40,form))
            m.mem_write(inner+i["up_click"],struct.pack("<II",0,0))
            for c in (box,child,plain,combo,other,typed,bare,button,inner):m.mem_write(c+i["owner"],struct.pack("<I",owner))
            m.mem_write(form+i["owner"],struct.pack("<I",0x1301800));m.mem_write(0x1301800+i["owner"],struct.pack("<I",0))
            calls=[]
            def native(vm,address,size,_):
                eax,edx=vm.reg_read(UC_X86_REG_EAX),vm.reg_read(UC_X86_REG_EDX)
                results={i["find_window"]:control,i["get_value"]:value,stub:index,stub+0x20:count}
                if address==i["find_window"]:calls.append(("find",eax))
                elif address==i["set_value"]:calls.append(("value",eax,edx))
                elif address==stub+0x10:calls.append(("index",eax,edx))
                elif address==stub+0x50:calls.append(("change",eax,edx))
                elif address in (stub+0x30,stub+0x40):calls.append(("up" if address==stub+0x30 else "down",eax,edx))
                elif address not in results:return
                top=vm.reg_read(UC_X86_REG_ESP);vm.reg_write(UC_X86_REG_EAX,results.get(address,0))
                for reg in (UC_X86_REG_ECX,UC_X86_REG_EDX):vm.reg_write(reg,0xdead)        # callers keep nothing there
                vm.reg_write(UC_X86_REG_EIP,struct.unpack("<I",vm.mem_read(top,4))[0]);vm.reg_write(UC_X86_REG_ESP,top+4)
            m.hook_add(UC_HOOK_CODE,native)
            m.mem_write(sp,struct.pack("<IIII",stop,handled,point,delta&0xffffffff));m.mem_write(handled,b"\0")
            for reg,v in ((UC_X86_REG_EAX,form),(UC_X86_REG_EDX,form),(UC_X86_REG_ECX,shift),(UC_X86_REG_ESP,sp),
                          (UC_X86_REG_EBX,0x77),(UC_X86_REG_ESI,0x88),(UC_X86_REG_EDI,0x99),(UC_X86_REG_EBP,0xaa)):m.reg_write(reg,v)
            m.emu_start(handler,stop,count=2000)
            self.assertEqual([m.reg_read(r) for r in (UC_X86_REG_ESP,UC_X86_REG_EBX,UC_X86_REG_ESI,UC_X86_REG_EDI,UC_X86_REG_EBP)],
                             [sp+16,0x77,0x88,0x99,0xaa])
            self.assertEqual(calls[:1],[("find",point)])
            return calls[1:],m.mem_read(handled,1)[0]
        self.assertEqual(run(box,120),([("value",box,105)],1))
        self.assertEqual(run(box,-120),([("value",box,95)],1))
        self.assertEqual(run(box,-120,shift=1),([("value",box,50)],1))        # Shift: ten steps
        self.assertEqual(run(child,120,increment=100),([("value",child,200)],1))
        self.assertEqual(run(combo,120),([("index",combo,4),("change",form,combo)],1))   # armour: one item thicker
        self.assertEqual(run(combo,-120,shift=1),([("index",combo,0),("change",form,combo)],1))   # clamped at the top
        self.assertEqual(run(combo,120,index=5),([],1))                 # already the last item: nothing changes
        self.assertEqual(run(combo,120,count=0),([],0))
        self.assertEqual(run(other,120),([("index",other,4),("change",form,other)],1))   # text lists too (Accommodation)
        self.assertEqual(run(typed,120),([],0))                         # Ship type (and Nation): native
        self.assertEqual(run(bare,120),([],0))                          # a list without OnChange: native
        self.assertEqual(run(button,120),([("up",form,button)],1))      # spin buttons click themselves
        self.assertEqual(run(button,-120,shift=1),([("down",form,button)]*10,1))
        self.assertEqual(run(inner,120),([],0))                         # no click handler
        self.assertEqual(run(plain,120),([],0))                         # other controls: not handled
        self.assertEqual(run(0,120),([],0))                             # nothing under the pointer
        self.assertEqual(run(box,120,owner=0x1301400),([],0))           # another form's box
        self.assertEqual(run(box,120,owner=0x1301800),([],0))           # owned by something the form does not own

    def test_designer_form_show_installs_the_wheel_once_and_keeps_another_handler(self):
        i=self.info;hook,handler,form=0x1200e00,0x1200c00,0x1301000
        for existing,expected in ((0,handler),(handler,handler),(0x4444,0x4444)):
            m=self.vm();m.mem_write(hook,qol.wheel_hook(hook,handler,i));globe=0x1302800
            m.mem_write(form+i["on_mouse_wheel"],struct.pack("<II",existing,0x5555));m.mem_write(form+0xe67,b"\x01")
            m.mem_write(form+i["picture"],struct.pack("<I",globe if existing!=handler else 0))
            m.reg_write(UC_X86_REG_EBX,form)
            m.emu_start(hook,i["form_show"]+7,count=100)
            code,data=struct.unpack("<II",m.mem_read(form+i["on_mouse_wheel"],8))
            self.assertEqual((code,data),(expected,form if expected==handler else 0x5555))
            self.assertEqual(m.mem_read(form+0xe67,1)[0],0)             # FormShow's own store still runs
            self.assertEqual(m.mem_read(globe+i["rotate_button"],1)[0],2 if existing!=handler else 0)   # middle-drag pans

    def install_protected(self,m,info=None,addr=0x1205000):
        info = self.info if info is None else info
        src = qol.HOMELANDS if info["settings"]["allow_semi_home_invasions"] else qol.SEMI_HOMES
        names=[]; cursor=0x1301000
        for n in src: names.append(self.literal(m,cursor,n)); cursor+=0x80
        m.mem_write(addr,qol.is_protected_thunk(addr,names,info))
        return addr, cursor

    def test_tier1_protects_homelands_and_allows_semi_homes_by_default(self):
        i=self.info; thunk=0x1200000
        self.assertEqual(i["settings"]["allow_semi_home_invasions"], 1)
        # Default (allow_semi_home_invasions=1): Value>=200 HOMELANDS always blocked; all 9 SEMI_HOMES & colonies open
        cases = (
            (5,"Ceylon",False),(8,"The Netherlands",False),(15,"Western Australia",False),(40,"India",False),
            (60,"Egypt",False),(100,"United Kingdom",False),(200,"Germany",True),(200,"Eastern USA",True),
            (200,"Java",True),(200,"United Kingdom",True),(200,"Western France",True),
            (200,"Southern France",False),(60,"Southern France",False),(200,"Western USA",False),(100,"Western USA",False),
            (200,"Gulf coast",False),(80,"Gulf coast",False),(200,"Eastern Spain",False),(40,"Eastern Spain",False),
            (200,"Italian East Coast",False),(40,"Italian East Coast",False),(200,"Southeastern seaboard",False),
            (200,"Eastern Germany",False),(200,"Russian Far East",False),(200,"Southern China",False),
        )
        for value,name,blocked in cases:
            for item in i["invasions"]:
                m=self.vm(); m.mem_write(0x301000,self.blob)
                prot, cursor = self.install_protected(m, i)
                text=self.literal(m,cursor,qol.HOMELAND_TEXT); possession=0x1302000
                m.mem_write(possession+0x58,struct.pack("<i",value))
                m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
                m.mem_write(thunk,qol.invasion_thunk(thunk,item,prot,text,i)); shown=[]
                def native(vm,address,size,_):
                    if address==i["message"]:
                        shown.append(vm.reg_read(UC_X86_REG_EAX)); top=vm.reg_read(UC_X86_REG_ESP)
                        vm.reg_write(UC_X86_REG_EIP,struct.unpack("<I",vm.mem_read(top,4))[0]); vm.reg_write(UC_X86_REG_ESP,top+4)
                m.hook_add(UC_HOOK_CODE,native)
                m.reg_write(UC_X86_REG_EAX,possession); m.reg_write(UC_X86_REG_ESP,0x1508000)
                end=self.execute(m,thunk,item["ok"],item["end"])
                self.assertEqual((end,shown),(item["end"],[text]) if blocked else (item["ok"],[]),(value,name))
                self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508000)
        # Opt-out allow_semi_home_invasions=0 protects ALL Value>=200 territories AND all 9 SEMI_HOMES
        strict = qol.discover(self.blob, 0x301000, {"allow_semi_home_invasions": 0})
        for value,name,blocked in ((200,"Southern France",True),(60,"Southern France",True),(200,"Western USA",True),
                                   (100,"Southern China",True),(200,"Germany",True),(200,"Northern Russia",True),
                                   (100,"Germany",False),(40,"India",False)):
            item = strict["invasions"][0]
            m=self.vm(); m.mem_write(0x301000,self.blob)
            prot, cursor = self.install_protected(m, strict)
            text=self.literal(m,cursor,qol.HOMELAND_TEXT); possession=0x1302000
            m.mem_write(possession+0x58,struct.pack("<i",value))
            m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(thunk,qol.invasion_thunk(thunk,item,prot,text,strict))
            def native2(vm,address,size,_):
                if address==strict["message"]:
                    top=vm.reg_read(UC_X86_REG_ESP)
                    vm.reg_write(UC_X86_REG_EIP,struct.unpack("<I",vm.mem_read(top,4))[0]); vm.reg_write(UC_X86_REG_ESP,top+4)
            m.hook_add(UC_HOOK_CODE,native2)
            m.reg_write(UC_X86_REG_EAX,possession); m.reg_write(UC_X86_REG_ESP,0x1508000)
            end=self.execute(m,thunk,item["ok"],item["end"])
            self.assertEqual(end, item["end"] if blocked else item["ok"], ("strict",value,name))
        # Native home-area blockade checks (0x6E6351, 0x6F6172) are NOT in INVASION patch specs
        for item in qol.INVASION: self.assertNotIn("blockade", item)

    def test_peace_terms_offer_tier2_and_semi_homes_by_default_and_block_homelands(self):
        i=self.info; strict=qol.discover(self.blob,0x301000,{"allow_semi_home_invasions":0}); thunk=0x1200000
        for value,name,offered in ((5,"Ceylon",True),(10,"Malta",True),(15,"Western Australia",True),
                                   (40,"India",True),(25,"South Afriica",True),(60,"Egypt",True),
                                   (200,"Southern France",True),(60,"Southern France",True),
                                   (200,"Western USA",True),(200,"Germany",False),(200,"Java",False)):
            for item in i["peace"]:
                m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i); possession=0x1302000
                m.mem_write(possession+0x58,struct.pack("<i",value))
                m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
                m.mem_write(thunk,qol.peace_thunk(thunk,item,prot,i))
                m.reg_write(UC_X86_REG_EBX,possession); m.reg_write(UC_X86_REG_ESP,0x1508000)
                end=self.execute(m,thunk,item["ok"],item["skip"])
                self.assertEqual(end,item["ok"] if offered else item["skip"],(value,name,hex(item["site"])))
                self.assertEqual((m.reg_read(UC_X86_REG_ESP),m.reg_read(UC_X86_REG_EBX)),(0x1508000,possession))
        # With allow_semi_home_invasions=0, semi-homes are blocked from peace annexation
        for value,name in ((200,"Southern France"),(60,"Southern France"),(200,"Western USA")):
            item=strict["peace"][0]
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,strict); possession=0x1302000
            m.mem_write(possession+0x58,struct.pack("<i",value))
            m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(thunk,qol.peace_thunk(thunk,item,prot,strict))
            m.reg_write(UC_X86_REG_EBX,possession); m.reg_write(UC_X86_REG_ESP,0x1508000)
            self.assertEqual(self.execute(m,thunk,item["ok"],item["skip"]),item["skip"],("strict-peace",value,name))
        blob=self.blob   # the replaced checks: CMP [EBX+58h],0Bh / JGE skip (near, then short)
        for item,original in zip(i["peace"],("837b580b0f8d1d010000","837b580b7d7d")):
            self.assertEqual(blob[item["site"]-0x301000:item["site"]-0x301000+item["size"]].hex(),original)

    def test_invasion_range_whitelists_ui_and_turn_time_0x7c96fb_for_tier2_and_semi_homes(self):
        i=self.info; thunk=0x1200000; item=i["invasion_range"]; frame=0x1509000
        self.assertIn(0x7C96FB, item["players"])
        for value,name,caller,opened in ((5,"Ceylon",0x7c9381,True),(40,"India",item["players"][0],True),
                                         (40,"India",0x7C96FB,True),(40,"India",0x7c937b,False),
                                         (200,"Southern France",0x7C96FB,True),(200,"Southern France",0x7c937b,False),
                                         (200,"Germany",item["players"][1],False)):
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i); possession=0x1302000
            m.mem_write(possession+0x58,struct.pack("<i",value))
            m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(frame-0xc,struct.pack("<I",possession)); m.mem_write(frame+4,struct.pack("<I",caller))
            m.mem_write(thunk,qol.range_thunk(thunk,item,prot,i))
            m.reg_write(UC_X86_REG_EBP,frame); m.reg_write(UC_X86_REG_ESP,0x1508000)
            end=self.execute(m,thunk,item["ok"],item["zero"])
            self.assertEqual(end,item["ok"] if opened else item["zero"],(value,name,hex(caller)))
            self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508000)

    def literal(self,m,address,value):
        m.mem_write(address,struct.pack("<HHiI",1200,2,-1,len(value))+value.encode("utf-16-le")+b"\0\0")
        return address+12

    def test_target_button_allows_tier2_and_semi_homes_at_war_and_neutrals_only_in_peace(self):
        i=self.info; thunk=0x1200000; at_war_stub=0x1210000; item=dict(i["colony"],at_war=at_war_stub)
        for owner,at_war,relation,value,name,enabled in (
                (0,0,0,8,"The Netherlands",1),(0,1,0,8,"The Netherlands",0),   # neutral: peace only, blocked at war!
                (0,0,0,4,"Chile",1),(0,1,0,4,"Chile",0),
                (1,1,50,40,"India",1),(1,1,50,25,"South Afriica",1),           # Tier 2 at war: enabled
                (1,1,50,200,"Southern France",1),(1,1,50,60,"Southern France",1), # Semi-home open by default
                (1,1,50,200,"Germany",0),(1,0,30,5,"Ceylon",0)):               # Primary homeland always disabled
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i)
            m.mem_write(at_war_stub,b"\xb8"+struct.pack("<I",at_war)+b"\xc3")
            possession,nation=0x1302000,0x1304000
            m.mem_write(possession+0x61,struct.pack("<I",nation if owner else 0))
            m.mem_write(nation+0x256,struct.pack("<i",relation))
            m.mem_write(possession+0x58,struct.pack("<i",value))
            m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(thunk,qol.target_button_thunk(thunk,item,prot,i))
            m.reg_write(UC_X86_REG_EBX,possession); m.reg_write(UC_X86_REG_ESP,0x1508000)
            self.execute(m,thunk,item["ui_set"])
            self.assertEqual(m.reg_read(UC_X86_REG_EDX)&0xff,enabled,(owner,at_war,relation,value,name))
            self.assertEqual(m.reg_read(UC_X86_REG_ESP),0x1508000)

    def test_wartime_turn_thunk_allows_tier2_and_semi_homes_and_blocks_free_neutral_grabs(self):
        i=self.info; thunk=0x1200000; item=i["colony"]
        main,nation,possession,slot=0x1305000,0x1304000,0x1302000,0x1307000
        for owner,relation,value,name,end,cleared in (
                (0,0,8,"The Netherlands","skip",False),   # Neutral skipped at war (no free wartime grab)
                (1,30,5,"Ceylon","skip",False),
                (1,50,40,"India","proceed",False),
                (1,50,25,"South Afriica","proceed",False),
                (1,50,200,"Southern France","proceed",False),
                (1,50,200,"Germany","skip",True)):
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i)
            m.mem_write(main+0x4a8c,struct.pack("<I",possession)); m.mem_write(slot,struct.pack("<I",possession))
            m.mem_write(possession+0x61,struct.pack("<I",nation if owner else 0))
            m.mem_write(nation+0x256,struct.pack("<i",relation))
            m.mem_write(possession+0x58,struct.pack("<i",value))
            m.mem_write(possession+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(thunk,qol.turn_thunk(thunk,item,prot,i))
            for reg,v in ((UC_X86_REG_EBX,main),(UC_X86_REG_ESI,slot),(UC_X86_REG_ESP,0x1508000)): m.reg_write(reg,v)
            self.assertEqual(self.execute(m,thunk,item["skip"],item["proceed"]),item[end],(owner,value,name))
            self.assertEqual(struct.unpack("<I",m.mem_read(main+0x4a8c,4))[0], 0 if cleared else possession)

    def test_tier2_check_for_invasion_battles_and_enemy_typo_fix(self):
        i=self.info; t2=i["tier2"]; main,poss=0x1305000,0x1302000
        for value,name,survives in ((40,"India",True),(25,"South Afriica",True),(60,"Egypt",True),
                                    (200,"Southern France",True),(200,"Western USA",True),(200,"Germany",False)):
            # Player target check (0x7E0262 -> clears 0x4a8c only if Tier 1)
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i)
            m.mem_write(main+0x4a8c,struct.pack("<I",poss)); m.mem_write(main+0x4a94,struct.pack("<I",poss))
            m.mem_write(poss+0x58,struct.pack("<i",value))
            m.mem_write(poss+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(0x1200000,qol.battle_target_thunk(0x1200000,0x4a8c,t2["player_next"],prot))
            m.reg_write(UC_X86_REG_EAX,poss); m.reg_write(UC_X86_REG_EBX,main); m.reg_write(UC_X86_REG_ESP,0x1508000)
            self.execute(m,0x1200000,t2["player_next"])
            self.assertEqual(struct.unpack("<I",m.mem_read(main+0x4a8c,4))[0], poss if survives else 0, ("player",name))
            # Enemy target check (0x7E027A -> clears 0x4a94, NEVER clobbering player's 0x4a8c!)
            m2=self.vm(); m2.mem_write(0x301000,self.blob); prot,_=self.install_protected(m2,i)
            m2.mem_write(main+0x4a8c,struct.pack("<I",0xdeadbeef)); m2.mem_write(main+0x4a94,struct.pack("<I",poss))
            m2.mem_write(poss+0x58,struct.pack("<i",value))
            m2.mem_write(poss+0x54,struct.pack("<I",self.literal(m2,0x1303000,name)))
            m2.mem_write(0x1200000,qol.battle_target_thunk(0x1200000,0x4a94,t2["enemy_next"],prot))
            m2.reg_write(UC_X86_REG_EAX,poss); m2.reg_write(UC_X86_REG_EBX,main); m2.reg_write(UC_X86_REG_ESP,0x1508000)
            self.execute(m2,0x1200000,t2["enemy_next"])
            self.assertEqual(struct.unpack("<I",m2.mem_read(main+0x4a8c,4))[0], 0xdeadbeef)
            self.assertEqual(struct.unpack("<I",m2.mem_read(main+0x4a94,4))[0], poss if survives else 0, ("enemy",name))

    def test_tier2_surprise_invasion_and_ground_combat_scaling(self):
        i=self.info; t2=i["tier2"]; poss=0x1302000
        for site,ok_addr,blocked_addr in t2["surprise"]:
            for value,name,allowed in ((40,"India",True),(15,"Western Australia",True),
                                       (200,"Southern France",True),(200,"Germany",False)):
                m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i)
                m.mem_write(poss+0x58,struct.pack("<i",value))
                m.mem_write(poss+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
                m.mem_write(0x1200000,qol.surprise_thunk(0x1200000,ok_addr,blocked_addr,prot))
                m.reg_write(UC_X86_REG_EBX,poss); m.reg_write(UC_X86_REG_ESP,0x1508000)
                self.assertEqual(self.execute(m,0x1200000,ok_addr,blocked_addr), ok_addr if allowed else blocked_addr)
        # Ground combat scaling: small colonies native; India (40) -> 13% / 37%; Value=60..200 (semi-homes) -> 8% / 42%
        for val,exp_capture,exp_counter in ((5,25,25),(10,20,30),(15,19,31),(25,17,33),(40,13,37),(60,8,42),(100,8,42),(200,8,42)):
            m=self.vm(); m.mem_write(poss+0x58,struct.pack("<i",val))
            m.mem_write(0x1200000,qol.combat_capture_thunk(0x1200000,t2["capture_back"]))
            m.reg_write(UC_X86_REG_EAX,77); m.reg_write(UC_X86_REG_EDX,poss)
            self.execute(m,0x1200000,t2["capture_back"])
            self.assertEqual((m.reg_read(UC_X86_REG_EAX),m.reg_read(UC_X86_REG_ECX)),(77,exp_capture),val)
            m2=self.vm(); m2.mem_write(poss+0x58,struct.pack("<i",val))
            m2.mem_write(0x1200000,qol.combat_counter_thunk(0x1200000,t2["counter_back"]))
            m2.reg_write(UC_X86_REG_EAX,77); m2.reg_write(UC_X86_REG_EDX,poss)
            self.execute(m2,0x1200000,t2["counter_back"])
            self.assertEqual((m2.reg_read(UC_X86_REG_EAX),m2.reg_read(UC_X86_REG_EDX)),(77,exp_counter),val)

    def test_tier3_peacetime_neutral_expedition_resistance_cost_and_tension(self):
        i=self.info; thunk=0x1200000
        main,player,sens,regional,other,area,poss,slot,frame = (
            0x1305000,0x1310000,0x1310400,0x1310800,0x1310c00,0x1311000,0x1302000,0x1311400,0x1509000)
        nations_list,nations_items,area_poss_list,area_poss_items,other_poss = (
            0x1312000,0x1312100,0x1312200,0x1312300,0x1302400)
        stubs=dict(at_war=0x1210000,weather=0x1210100,strength=0x1210200,random=0x1210300,change_owner=0x1210400)
        item=dict(i["colony"],**stubs)
        def run_turn(at_war=0,val=8,name="The Netherlands",inv_count=0,strength=40,roll=10):
            m=self.vm(); m.mem_write(0x301000,self.blob); prot,_=self.install_protected(m,i)
            for k,res in (("at_war",at_war),("weather",1),("strength",strength),("random",roll)):
                m.mem_write(stubs[k],b"\xb8"+struct.pack("<I",res)+b"\xc3")
            # ChangePossessionOwner stub (ret 4): record call in [0x1309000..0x1309010] and set [edx+0x61]=ecx
            m.mem_write(stubs["change_owner"],
                        b"\x89\x4a\x61\xa3"+struct.pack("<I",0x1309000)+b"\x89\x15"+struct.pack("<I",0x1309004)+
                        b"\x89\x0d"+struct.pack("<I",0x1309008)+b"\xc2\x04\x00")
            m.mem_write(item["minimum"],struct.pack("<i",3))
            m.mem_write(main+0x3204,struct.pack("<I",player)); m.mem_write(main+0x4a8c,struct.pack("<I",poss))
            m.mem_write(main+0x4a90,struct.pack("<i",inv_count)); m.mem_write(main+0xae4,struct.pack("<I",nations_list))
            m.mem_write(nations_list+4,struct.pack("<II",nations_items,4))
            for idx,nat in enumerate((player,sens,regional,other)):
                m.mem_write(nations_items+4*idx,struct.pack("<I",nat))
            m.mem_write(player+i["funds"],struct.pack("<i",100000))
            for nat in (sens,regional,other): m.mem_write(nat+0x256,struct.pack("<i",5))
            m.mem_write(area+0x58,struct.pack("<I",sens)); m.mem_write(area+0x84,struct.pack("<I",area_poss_list))
            m.mem_write(area_poss_list+4,struct.pack("<II",area_poss_items,2))
            m.mem_write(area_poss_items,struct.pack("<II",poss,other_poss))
            m.mem_write(other_poss+0x61,struct.pack("<I",regional))
            m.mem_write(frame-0x14,struct.pack("<I",area)); m.mem_write(slot,struct.pack("<I",poss))
            m.mem_write(poss+0x61,struct.pack("<I",0)); m.mem_write(poss+0x58,struct.pack("<i",val))
            m.mem_write(poss+0x54,struct.pack("<I",self.literal(m,0x1303000,name)))
            m.mem_write(thunk,qol.peace_neutral_thunk(thunk,item,prot,i))
            for reg,v in ((UC_X86_REG_EBX,main),(UC_X86_REG_ESI,slot),(UC_X86_REG_EDI,0x5555),
                          (UC_X86_REG_EBP,frame),(UC_X86_REG_ESP,0x1508000)): m.reg_write(reg,v)
            end=self.execute(m,thunk,item["at_war_continue"],item["peace_skip"])
            self.assertEqual((m.reg_read(UC_X86_REG_ESP),m.reg_read(UC_X86_REG_EDI)),(0x1508000,0x5555))
            rd=lambda a: struct.unpack("<i",m.mem_read(a,4))[0]
            return dict(end=end, owner=rd(poss+0x61), target=rd(main+0x4a8c), count=rd(main+0x4a90),
                        funds=rd(player+i["funds"]), sens_t=rd(sens+0x256), reg_t=rd(regional+0x256),
                        other_t=rd(other+0x256), changed_camp=rd(0x1309000))
        # At war -> continues to normal wartime path
        self.assertEqual(run_turn(at_war=1)["end"], item["at_war_continue"])
        # Turn 1 in peace -> stages beachhead (count 0 -> 1), NO instant 1-turn flip!
        r1 = run_turn(at_war=0, val=8, inv_count=0, strength=40, roll=0)
        self.assertEqual((r1["end"],r1["owner"],r1["count"],r1["funds"]),(item["peace_skip"],0,1,100000))
        # Insufficient fleet for Value=8 (need > 2*3+1+16 = 23) -> delayed
        r_weak = run_turn(at_war=0, val=8, inv_count=1, strength=23, roll=0)
        self.assertEqual((r_weak["owner"],r_weak["count"]),(0,1))
        # Turn 2 victory on The Netherlands (Value=8): ChangePossessionOwner, -4000 funds, sens +6, regional +2, other +0
        r_nl = run_turn(at_war=0, val=8, name="The Netherlands", inv_count=1, strength=40, roll=10)
        self.assertEqual((r_nl["owner"],r_nl["target"],r_nl["count"],r_nl["changed_camp"]),(player,0,0,main))
        self.assertEqual((r_nl["funds"],r_nl["sens_t"],r_nl["reg_t"],r_nl["other_t"]),(96000,11,7,5))
        # Turn 2 victory on small neutral Chile (Value=4): -2000 funds, sens +3, regional +1, other +0
        r_cl = run_turn(at_war=0, val=4, name="Chile", inv_count=1, strength=40, roll=10)
        self.assertEqual((r_cl["owner"],r_cl["funds"],r_cl["sens_t"],r_cl["reg_t"],r_cl["other_t"]),(player,98000,8,6,5))
        # High-value decolonized neutral India (Value=40): Turn 2 still resists (min 3 turns!); Turn 3 costs -60000 funds, sens +15, regional +5
        r_in2 = run_turn(at_war=0, val=40, name="India", inv_count=1, strength=120, roll=0)
        self.assertEqual((r_in2["owner"],r_in2["count"],r_in2["funds"]),(0,2,100000))
        r_in3 = run_turn(at_war=0, val=40, name="India", inv_count=2, strength=120, roll=10)
        self.assertEqual((r_in3["owner"],r_in3["target"],r_in3["funds"],r_in3["sens_t"],r_in3["reg_t"],r_in3["other_t"]),
                         (player,0,40000,20,10,5))

    def test_peace_cost_caps_semi_homes_at_60_warscore(self):
        pc = self.info["peace_cost"]; as_stub = 0x1210000
        item = dict(pc, as_class=as_stub)
        for val, added in ((5,5),(15,15),(40,40),(60,60),(100,60),(200,60)):
            m = self.vm(); poss = 0x1302000
            m.mem_write(as_stub, b"\xc3")   # AsClass returns EAX (poss)
            m.mem_write(poss+0x58, struct.pack("<i", val))
            m.mem_write(0x1200000, qol.peace_cost_thunk(0x1200000, item))
            m.reg_write(UC_X86_REG_EAX, poss); m.reg_write(UC_X86_REG_EDI, 10); m.reg_write(UC_X86_REG_ESP, 0x1508000)
            self.execute(m, 0x1200000, item["back"])
            self.assertEqual(m.reg_read(UC_X86_REG_EDI), 10+added, val)

    def test_invasion_code_fits_its_reserved_space(self):
        i=self.info; strict=qol.discover(self.blob,0x301000,{"allow_semi_home_invasions":0})
        names_semi=[0x1300000+k*0x40 for k in range(len(qol.SEMI_HOMES))]
        names_home=[0x1300000+k*0x40 for k in range(len(qol.HOMELANDS))]
        p=0x1200000; layout=qol.INVASION_CODE; t2=i["tier2"]
        sizes=dict(
            protected=max(len(qol.is_protected_thunk(p,names_semi,strict)),len(qol.is_protected_thunk(p,names_home,i))),
            ui=len(qol.target_button_thunk(p,i["colony"],p,i)),
            turn=len(qol.turn_thunk(p,i["colony"],p,i)),
            range=len(qol.range_thunk(p,i["invasion_range"],p,i)),
            battle_target=len(qol.battle_target_thunk(p,0x4a8c,t2["player_next"],p)),
            enemy_target=len(qol.battle_target_thunk(p,0x4a94,t2["enemy_next"],p)),
            combat_counter=len(qol.combat_counter_thunk(p,t2["counter_back"])),
            combat_capture=len(qol.combat_capture_thunk(p,t2["capture_back"])),
            peace_neutral=len(qol.peace_neutral_thunk(p,i["colony"],p,i)),
            peace_cost=len(qol.peace_cost_thunk(p,i["peace_cost"])),
            literals=sum((12+2*len(v)+2+15)&~15 for v in qol.HOMELANDS+(qol.HOMELAND_TEXT,)))
        for key,size in sizes.items(): self.assertLessEqual(size,layout[key][1],key)
        for (_,room),item in zip(layout["invasions"],i["invasions"]):
            self.assertLessEqual(len(qol.invasion_thunk(p,item,p,p,i)),room)
        for (_,room),item in zip(layout["peace"],i["peace"]):
            self.assertLessEqual(len(qol.peace_thunk(p,item,p,i)),room)
        for (_,room),(site,ok_a,blk_a) in zip(layout["surprise"],t2["surprise"]):
            self.assertLessEqual(len(qol.surprise_thunk(p,ok_a,blk_a,p)),room)
        spans=sorted([layout[k] for k in ("protected","ui","turn","range","battle_target","enemy_target",
                                          "combat_counter","combat_capture","peace_neutral","peace_cost","literals")]
                     +list(layout["invasions"])+list(layout["peace"])+list(layout["surprise"]))
        self.assertGreaterEqual(spans[0][0],0x1148)                 # after the procurement state block
        for (a,ra),(b,_) in zip(spans,spans[1:]): self.assertLessEqual(a+ra,b)
        self.assertLessEqual(spans[-1][0]+spans[-1][1],0x3000)       # inside the allocation

    def test_relocated_discovery_and_unknown_patch_fail_closed(self):
        delta=0x510000;moved=bytearray(self.blob)
        for off in audit.text_relocations():struct.pack_into("<I",moved,off,(struct.unpack_from("<I",moved,off)[0]+delta)&0xffffffff)
        found=qol.discover(bytes(moved),0x301000+delta)
        self.assertEqual(found["clock"],self.info["clock"]+delta)
        self.assertEqual(found["build"],self.info["build"]+delta)
        self.assertEqual((found["form_show"],found["spin_vmt"]),(self.info["form_show"]+delta,self.info["spin_vmt"]+delta))
        self.assertEqual((found["find_window"],found["ship_type"]),(self.info["find_window"]+delta,self.info["ship_type"]))
        self.assertEqual({k:v-delta for k,v in found["colony"].items()},self.info["colony"])
        self.assertEqual((found["programme"]["main_var"],found["programme"]["building_text"],found["programme"]["count"]),
                         (self.info["programme"]["main_var"]+delta,self.info["programme"]["building_text"]+delta,
                          self.info["programme"]["count"]+delta))
        changed=bytearray(self.blob);changed[0x97ba3c-0x301000]^=1
        with self.assertRaises(ValueError):qol.discover(bytes(changed),0x301000)


class BuildingProgrammeTests(unittest.TestCase):
    """The government building programme counts only ships of the minimum size: the game's own count, run in the
    emulator with the generated page and patches."""
    PAGE,MAIN,NATIONS,ITEMS,STACK,RETURN=0x1200000,0x1301000,0x1302000,0x1302100,0x1508000,0x120f000
    BB,BC,CA,CL,DD,SS,BIG,CRUISERS=0,1,3,4,9,14,18,19
    PLAYER=[(BB,30000,False,0),(BB,26000,True,0),(BB,10000,True,0),(BC,28000,True,1),(CL,8000,False,0),(DD,1500,False,0)]
    OTHER=[(BB,50000,False,0),(BC,40000,False,0),(CA,12000,False,0),(CL,6000,False,0)]

    @classmethod
    def setUpClass(cls):
        cls.blob=(HERE/"native-designer-inspection.text.bin").read_bytes()
        cls.info=qol.discover(cls.blob,0x301000)

    def world(self,docks=30000,percent=60):
        info=dict(self.info,settings=dict(self.info["settings"],build_programme_min_percent=percent))
        m=Uc(UC_ARCH_X86,UC_MODE_32)
        for address,size in ((0,0x1000),(0x300000,0x800000),(0x1200000,0x20000),(0x1300000,0x100000),(0x1500000,0x10000)):
            m.mem_map(address,size)
        m.mem_write(0x301000,self.blob)
        image,sites=qol.programme_code(self.PAGE,info)
        m.mem_write(self.PAGE,image)
        for _,site,old,new in sites:
            self.assertEqual(bytes(m.mem_read(site,len(old))),old); m.mem_write(site,new)
        put=lambda address,value,size=4:m.mem_write(address,(value&(1<<8*size)-1).to_bytes(size,"little"))
        p=info["programme"]
        put(p["main_var"],self.MAIN); put(self.MAIN+0xAE4,self.NATIONS); put(self.NATIONS+4,self.ITEMS); put(self.NATIONS+8,2)
        self.nations=[]
        for i,ships in enumerate((self.PLAYER,self.OTHER)):
            nation=0x1310000+i*0x10000; self.nations.append(nation)
            put(self.ITEMS+4*i,nation); put(nation+0x11D,docks)
            put(nation+0x109,nation+0x1000); put(nation+0x1004,nation+0x1100); put(nation+0x1008,len(ships))
            for j,(kind,tons,building,cancelled) in enumerate(ships):
                ship=nation+0x2000+j*0x100; put(nation+0x1100+4*j,ship)
                put(ship+0x14,kind,1); put(ship+0x2B,tons); put(ship+0x41,0 if building else 1,1)
                put(ship+0x25,50 if building else 100); put(ship+0x58,cancelled,1)
        put(self.MAIN+0x3204,self.nations[0])
        def boundary(vm,address,size,data):   # GetRemainingBuildTime: its error dialog would need ship data
            if address==0x821B38:
                sp=vm.reg_read(UC_X86_REG_ESP); vm.reg_write(UC_X86_REG_EAX,5)
                vm.reg_write(UC_X86_REG_EIP,int.from_bytes(vm.mem_read(sp,4),"little")); vm.reg_write(UC_X86_REG_ESP,sp+4)
        m.hook_add(UC_HOOK_CODE,boundary)
        self.at={k:self.PAGE+v for k,v in qol.PROGRAMME_CODE.items()}
        return m

    def call(self,m,address,**registers):
        m.mem_write(self.STACK-4,self.RETURN.to_bytes(4,"little"))
        for name,value in dict(dict(EBX=0x2345,ESI=0x4567,EDI=0x5678,EBP=0x1509000,ESP=self.STACK-4),**registers).items():
            m.reg_write(globals()["UC_X86_REG_"+name],value)
        m.emu_start(address,self.RETURN,count=500000)
        self.assertEqual([m.reg_read(r) for r in (UC_X86_REG_EBX,UC_X86_REG_ESI,UC_X86_REG_EBP,UC_X86_REG_ESP)],
                         [0x2345,0x4567,0x1509000,self.STACK])
        return m.reg_read(UC_X86_REG_EAX)

    def test_the_minimum_is_a_share_of_the_world_average_in_service_capped_by_the_docks(self):
        m=self.world()
        minimum=lambda kind:self.call(m,self.at["minimum"],EAX=self.nations[0],EDX=kind)
        # B, BB or BC in service: 30,000, 50,000, 40,000 t (building ships do not count): 60% of 40,000
        self.assertEqual([minimum(self.BIG),minimum(self.BB),minimum(self.CRUISERS),minimum(self.DD),minimum(self.SS),
                          minimum(self.CA)],[24000,24000,5100,900,0,7200])            # 60% of 8,666 t: 5,199.6
        self.assertEqual(self.call(self.world(docks=20000),self.at["minimum"],EAX=self.nations[0],EDX=self.BIG),18000)
        self.assertEqual(self.call(self.world(percent=75),self.at["minimum"],EAX=self.nations[0],EDX=self.BIG),27000)

    def test_only_ships_of_the_minimum_size_count_at_the_review(self):
        m=self.world()
        count=self.info["programme"]["count"]
        self.assertEqual(self.call(m,count,EAX=self.nations[0],EDX=self.BIG,ECX=0),2)        # the game alone: any size
        self.assertEqual(self.call(m,self.at["counted"],EAX=self.nations[0],EDX=self.BIG,ECX=0),1)
        self.assertEqual(self.call(m,count,EAX=self.nations[0],EDX=self.BIG,ECX=0),2)        # other counts stay native
        self.assertEqual(int.from_bytes(m.mem_read(self.at["slot"],4),"little"),0)
        for site in self.info["programme"]["reviews"]+(self.info["programme"]["shown"],):   # the three counts call it
            self.assertEqual(site+5+struct.unpack("<i",m.mem_read(site+1,4))[0],self.at["counted"])

    def line(self,m,kind):
        put=lambda address,value,size=4:m.mem_write(address,(value&(1<<8*size)-1).to_bytes(size,"little"))
        put(self.nations[0]+0x2B6,kind,1)
        site=self.info["programme"]["line"]
        for name,value in dict(EAX=0x11,EBX=0x2345,ESI=0x4567,EDI=self.MAIN,EBP=0x1509000,ESP=self.STACK).items():
            m.reg_write(globals()["UC_X86_REG_"+name],value)
        m.emu_start(site,site+5,count=200000)
        self.assertEqual([m.reg_read(r) for r in (UC_X86_REG_EBX,UC_X86_REG_ESI,UC_X86_REG_EDI,UC_X86_REG_ESP)],
                         [0x2345,0x4567,self.MAIN,self.STACK-4])
        pointer=int.from_bytes(m.mem_read(self.STACK-4,4),"little")
        return pointer,bytes(m.mem_read(pointer,2*int.from_bytes(m.mem_read(pointer-4,4),"little"))).decode("utf-16-le")

    def test_the_main_screen_line_shows_the_minimum(self):
        m=self.world()
        self.assertEqual(self.line(m,self.BIG)[1]," (24,000 t or more) building")
        self.assertEqual(self.line(m,self.DD)[1]," (900 t or more) building")
        self.assertEqual(self.line(m,self.SS),(self.info["programme"]["building_text"]," building"))


class InvasionGuardTests(unittest.TestCase):
    """Invasions fit the possession's owner: the guards, run in the emulator on the patched native sites."""
    PAGE,VAR,CAMPAIGN,PLAYER,ENEMY,THIRD,POSSESSION,FRAME,STACK=(0x1200000,0x1300F00,0x1301000,0x1310000,0x1320000,
                                                                0x1330000,0x1340000,0x1509000,0x1508000)

    @classmethod
    def setUpClass(cls):
        cls.blob=(HERE/"native-designer-inspection.text.bin").read_bytes()
        cls.info=qol.discover(cls.blob,0x301000)
        cls.g=cls.info["guards"]

    def world(self,owner):
        m=Uc(UC_ARCH_X86,UC_MODE_32)
        for address,size in ((0x300000,0x800000),(0x1200000,0x20000),(0x1300000,0x100000),(0x1500000,0x10000)):
            m.mem_map(address,size)
        m.mem_write(0x301000,self.blob)
        image,sites=qol.guards_code(self.PAGE,self.info); m.mem_write(self.PAGE,image)
        for _,site,old,new in sites:
            self.assertEqual(bytes(m.mem_read(site,len(old))),old); m.mem_write(site,new)
        self.put=lambda address,value,size=4:m.mem_write(address,(value&(1<<8*size)-1).to_bytes(size,"little"))
        self.put(self.VAR,self.CAMPAIGN); self.put(self.CAMPAIGN+0x3204,self.PLAYER); self.put(self.POSSESSION+0x61,owner)
        self.put(self.ENEMY+0x256,50); self.put(self.THIRD+0x256,10)                        # at war; at peace
        return m

    def run_to(self,m,start,ends,**registers):
        for name,value in dict(dict(ESP=self.STACK,EBP=self.FRAME),**registers).items():
            m.reg_write(globals()["UC_X86_REG_"+name],value)
        hook=m.hook_add(UC_HOOK_CODE,lambda vm,address,size,_:vm.emu_stop() if address in ends else None)
        try:m.emu_start(start,0,count=1000)
        finally:m.hook_del(hook)
        return m.reg_read(UC_X86_REG_EIP)

    def get(self,m,address): return int.from_bytes(m.mem_read(address,4),"little",signed=True)

    def test_unopposed_enemy_troops_land_only_on_our_possessions(self):
        g=self.g   # Weihaiwei: the PRC's own possession, the PRC the invader, the player the East Asian Federation
        for owner,invader,lands in ((self.PLAYER,2,True),(self.ENEMY,2,False),(self.THIRD,2,False),(0,2,False),
                                    (self.PLAYER,-1,False)):
            m=self.world(owner); self.put(self.CAMPAIGN+0x4A98,invader); self.put(self.CAMPAIGN+0x4A94,self.POSSESSION)
            end=self.run_to(m,g["unopposed"],(g["unopposed_go"],g["unopposed_skip"]),EAX=self.CAMPAIGN)
            self.assertEqual(end,g["unopposed_go"] if lands else g["unopposed_skip"],(owner,invader))
            if invader>0 and not lands:                                                   # the plan is dropped
                self.assertEqual((self.get(m,self.CAMPAIGN+0x4A98),self.get(m,self.CAMPAIGN+0x4A94)),(-1,0))

    def test_surprise_landings_are_offered_only_at_possessions_of_nations_at_war_with_us(self):
        g=self.g
        for owner,flag,offered in ((self.ENEMY,1,True),(self.ENEMY,0,False),(self.PLAYER,1,False),(self.THIRD,1,False),
                                   (0,1,False)):
            m=self.world(owner); self.put(self.CAMPAIGN+0x33B2,self.POSSESSION); self.put(self.FRAME-0x1DB,flag,1)
            end=self.run_to(m,g["surprise"],(g["surprise_ask"],g["surprise_no"]),EAX=self.FRAME,EBX=self.VAR)
            self.assertEqual(end,g["surprise_ask"] if offered else g["surprise_no"],(owner,flag))

    def test_after_a_battle_enemy_troops_land_only_on_our_possessions(self):
        g=self.g
        for owner,lands in ((self.PLAYER,True),(self.ENEMY,False),(0,False)):
            m=self.world(owner); self.put(self.CAMPAIGN+0x4A98,2); self.put(self.CAMPAIGN+0x4A94,self.POSSESSION)
            self.put(self.POSSESSION+0x75,-1)
            end=self.run_to(m,g["landed"],(g["landed_back"],g["landed_end"]),EAX=self.POSSESSION,EBX=self.CAMPAIGN)
            self.assertEqual((end,self.get(m,self.POSSESSION+0x75)),(g["landed_back"],2) if lands else (g["landed_end"],-1),owner)
            if not lands: self.assertEqual((self.get(m,self.CAMPAIGN+0x4A98),self.get(m,self.CAMPAIGN+0x4A94)),(-1,0))

    def test_an_enemy_land_combat_at_a_possession_not_ours_stops(self):
        g=self.g; slot=self.CAMPAIGN+0x10
        for owner,attacker,end,after in ((self.PLAYER,2,g["combat_enemy"],2),    # an enemy attacking ours: native
                                         (self.ENEMY,2,g["combat_rest"],-1),      # China fighting China (existing saves)
                                         (0,2,g["combat_rest"],-1),               # an enemy attacking a neutral possession
                                         (self.ENEMY,0,g["combat_rest"],0),       # our troops attacking theirs: native
                                         (self.PLAYER,-1,g["combat_rest"],-1)):   # no combat
            m=self.world(owner); self.put(slot,self.POSSESSION); self.put(self.POSSESSION+0x75,attacker)
            stop=self.run_to(m,g["combat"],(g["combat_enemy"],g["combat_rest"]),ESI=slot,EBX=self.CAMPAIGN)
            self.assertEqual((stop,self.get(m,self.POSSESSION+0x75)),(end,after),(owner,attacker))
            if stop==g["combat_enemy"]: self.assertEqual(m.reg_read(UC_X86_REG_EDI),attacker)


class ShipStatusSamWrapTests(unittest.TestCase):
    """TdlgShipStatus lbSAM word-wrap + lbASW..lbMines non-overlapping shift + hover tooltip across 96/150/200% DPI."""
    def test_sam_label_wraps_shifts_below_idempotently_and_mirrors_hint(self):
        blob = (HERE/"native-designer-inspection.text.bin").read_bytes()
        info = qol.discover(blob, 0x301000)
        self.assertEqual(info["sam_wrap"]["site"], 0x6D6AEC)
        self.assertEqual(info["sam_wrap"]["set_top"], 0x450F24)
        CODE, STUBS, DATA, STACK = 0x100000, 0x200000, 0x300000, 0x400000
        BACK = STUBS + 0x200
        stubs = dict(set_text=STUBS+0x00, get_text=STUBS+0x10, set_word_wrap=STUBS+0x20,
                     set_show_hint=STUBS+0x30, set_top=STUBS+0x40, ustr_asg=STUBS+0x50, ustr_clr=STUBS+0x60)
        vmt_auto, vmt_bounds = STUBS+0x70, STUBS+0x80
        test_info = dict(sam_wrap=stubs)
        code = qol.sam_wrap_thunk(CODE, test_info)
        self.assertLessEqual(len(code), 0x200)
        F = qol.SAM_WRAP_FIELDS
        caption_text = "16 H SAM, 32 M SAM, 32 L SAM"

        for scale in (1.0, 1.5, 2.0):
            vm = Uc(UC_ARCH_X86, UC_MODE_32)
            for addr in (CODE, STUBS, DATA, STACK):
                vm.mem_map(addr, 0x10000)
            vm.mem_write(CODE, code)
            put = lambda a, v: vm.mem_write(a, (v & 0xFFFFFFFF).to_bytes(4, "little"))
            get = lambda a: struct.unpack("<i", vm.mem_read(a, 4))[0]
            form = DATA + 0x100
            lb_sam, lb_ssm, lb_asw, lb_t1, lb_t2, lb_mines, globe, vmt, str_buf = (
                DATA+0x1000, DATA+0x1100, DATA+0x1200, DATA+0x1300, DATA+0x1400, DATA+0x1500,
                DATA+0x1600, DATA+0x1800, DATA+0x2000
            )
            raw_str = struct.pack("<HHiI", 1200, 2, -1, len(caption_text)) + caption_text.encode("utf-16-le") + b"\0\0"
            vm.mem_write(str_buf, raw_str)
            cap_ptr = str_buf + 12
            put(vmt + F["set_auto_size"], vmt_auto)
            put(vmt + F["set_bounds"], vmt_bounds)
            put(lb_sam, vmt)
            put(form + F["lb_ssm"], lb_ssm)
            put(form + F["lb_sam"], lb_sam)
            put(form + F["lb_asw"], lb_asw)
            put(form + F["lb_torps1"], lb_t1)
            put(form + F["lb_torps2"], lb_t2)
            put(form + F["lb_mines"], lb_mines)
            put(form + F["globe"], globe)
            sam_l = int(round(6 * scale))
            ssm_t, sam_t = int(round(144 * scale)), int(round(159 * scale))
            asw_t, t1_t, t2_t, mines_t, fc_t = (int(round(y * scale)) for y in (175, 191, 207, 223, 255))
            globe_l = int(round(152 * scale))
            put(lb_ssm + F["top"], ssm_t)
            put(lb_sam + F["left"], sam_l); put(lb_sam + F["top"], sam_t)
            put(lb_asw + F["top"], asw_t); put(lb_t1 + F["top"], t1_t)
            put(lb_t2 + F["top"], t2_t); put(lb_mines + F["top"], mines_t)
            put(globe + F["left"], globe_l)

            calls = []
            def hook(uc, addr, size, _):
                eax, edx, ecx, esp = (uc.reg_read(UC_X86_REG_EAX), uc.reg_read(UC_X86_REG_EDX),
                                      uc.reg_read(UC_X86_REG_ECX), uc.reg_read(UC_X86_REG_ESP))
                pop = 4
                if addr == stubs["set_text"]:
                    calls.append(("SetText", eax, edx))
                elif addr == vmt_auto:
                    calls.append(("SetAutoSize", eax, edx & 0xFF))
                elif addr == stubs["set_word_wrap"]:
                    calls.append(("SetWordWrap", eax, edx & 0xFF))
                elif addr == stubs["set_show_hint"]:
                    calls.append(("SetShowHint", eax, edx & 0xFF))
                elif addr == stubs["set_top"]:
                    put(eax + F["top"], edx)
                    calls.append(("SetTop", eax, edx))
                elif addr == vmt_bounds:
                    h, w = get(esp+4), get(esp+8)
                    calls.append(("SetBounds", eax, edx, ecx, w, h))
                    pop = 12
                elif addr == stubs["get_text"]:
                    put(edx, cap_ptr)
                    calls.append(("GetText", eax))
                elif addr == stubs["ustr_asg"]:
                    put(eax, edx)
                    calls.append(("UStrAsg", eax, edx))
                elif addr == stubs["ustr_clr"]:
                    put(eax, 0)
                    calls.append(("UStrClr", eax))
                else:
                    return
                uc.reg_write(UC_X86_REG_EIP, get(esp))
                uc.reg_write(UC_X86_REG_ESP, esp + pop)

            vm.hook_add(UC_HOOK_CODE, hook, begin=STUBS, end=STUBS+0x100)
            def invoke():
                calls.clear()
                sp = STACK + 0x8000
                put(sp, BACK)
                vm.reg_write(UC_X86_REG_ESP, sp)
                vm.reg_write(UC_X86_REG_EBP, STACK + 0x9000)
                vm.reg_write(UC_X86_REG_EBX, form)
                vm.reg_write(UC_X86_REG_EAX, lb_ssm)
                vm.reg_write(UC_X86_REG_EDX, 0)
                vm.emu_start(CODE, BACK, count=10000)
                self.assertEqual(vm.reg_read(UC_X86_REG_EIP), BACK)
                self.assertEqual(vm.reg_read(UC_X86_REG_EBX), form)

            # First open: shifts lbASW..lbMines down so lbSAM has 2 clean lines above lbASW, below lbFC
            invoke()
            row = max(14, sam_t - ssm_t)
            extra = (sam_t + 2 * row + 2) - asw_t
            self.assertGreater(extra, 0)
            self.assertEqual(get(lb_asw + F["top"]), asw_t + extra)
            self.assertEqual(get(lb_t1 + F["top"]), t1_t + extra)
            self.assertEqual(get(lb_t2 + F["top"]), t2_t + extra)
            self.assertEqual(get(lb_mines + F["top"]), mines_t + extra)
            self.assertLessEqual(get(lb_mines + F["top"]) + row, fc_t)
            exp_h = (asw_t + extra) - sam_t - 2
            self.assertEqual(exp_h, 2 * row)
            self.assertLess(sam_t + exp_h, get(lb_asw + F["top"]))
            self.assertIn(("SetText", lb_ssm, 0), calls)
            self.assertIn(("SetAutoSize", lb_sam, 0), calls)
            self.assertIn(("SetWordWrap", lb_sam, 1), calls)
            self.assertIn(("SetShowHint", lb_sam, 1), calls)
            self.assertIn(("SetBounds", lb_sam, sam_l, sam_t, globe_l - sam_l - 4, exp_h), calls)
            self.assertEqual(get(lb_sam + F["hint"]), cap_ptr)

            # Second open on the same form instance: 100% idempotent (zero SetTop calls, identical bounds)
            invoke()
            self.assertFalse(any(c[0] == "SetTop" for c in calls))
            self.assertEqual(get(lb_asw + F["top"]), asw_t + extra)
            self.assertEqual(get(lb_mines + F["top"]), mines_t + extra)
            self.assertIn(("SetBounds", lb_sam, sam_l, sam_t, globe_l - sam_l - 4, exp_h), calls)


if __name__=="__main__":unittest.main(verbosity=2)
