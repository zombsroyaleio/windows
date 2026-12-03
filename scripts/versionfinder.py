"""Read Zombs Royale's version from Unity assets and game archives."""

from __future__ import annotations

import argparse
import base64
from collections import OrderedDict
from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import cache
import json
import lzma
from pathlib import Path
import plistlib
import re
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

ASSET_NAMES = ("data.unity3d", "globalgamemanagers")
ARCHIVE_SUFFIXES = {".zip", ".apk", ".ipa", ".xapk", ".apks"}

KEY = bytes.fromhex(
    "bfae9ba579bb0fbec4965e3254e4f084dedf9dd07a1aa17226c8436a565e1ecd1d8"
    "5e7f9fdf5cb0c6e7e8b0db156f14e8ef9fc26d53d54b1351ee30cdc3dabb1ffe"
    "edbe5b9fb4ffe04d69e72942430c41e1fdd10ba5ae1b2660883aa969e5e0d5dc52"
    "7393d350b4caebecb4df196318ece393c66157d94f1755e234c1c7debf13f2e1b25"
    "f93b8f3e4416deb2d46470045e5f1d50fa9a21f2a648c3ead6de9e4d9d0567797"
    "d754b8ceefe0b8d31d671ce0e797ca655bdd431b59e638c5cbd2b317f6e5b65397b"
    "cf7e84561ef214a4b0449e9f5d903ada6132e688032a161ede8ddd45a7b9bdb58bcc"
    "2e3e4bcd7116b10e4eb9bce695fd1471f5dea3cc9cfd6b71"
)
# BEGIN_BUILTIN_PLAYER_SETTINGS
# Source schema SHA-256: 84bce035deb71cb59a19bcb399062d65b60eeaed71c52ac24d296e059a673871
# PlayerSettings release layouts from AssetRipper/TypeTreeDumps.
SCHEMA_DATA = (
    "c-rmVYjfH<8VB&N(#dO<Vj#WE&dxw+F1sPHaV|UC>6{U^0^a&|WH|}DbH4jNvTQJ58`1+LY5uR;6HB%%>+(qYo%GxP4(_>#oWMW$"
    "@~zo0KGuv{>wE1W3SwdLgD(f_XLY0Ax-$;4pZ*pLm#$2t45Kga-;W(RiAQxS@ZNW#h|5bS47qrJH4XWd;Jg=mVf23F2BY^LbNu&b"
    "{$23*DDdCU?_B>6{kOWkHQ^qkf*cH8Hs!+PQab)PqDx&C@q^l5jM^P@BVPOV?cn74tVb6@5!kUM^?w;3=GS9Ca>hQl-#NadbT*Uh"
    "TjTpdt(_(L{=HV5%GfAXbE8zP#Z*bUQ4qLvz2n;=aO|N7?i`m3Dt%3gIJ;ST4}QmDSDF@8q(2Z2_a&3+V=X;er<P2Nx$N<Khd$j>"
    "iu9pz#0P$lYT36hx&E9{;ggwVaVk~dammH8;J?S*x2Ec@xulU4^nEBbef*I5(+lP;eWi{NY^q*X|M{2fN!eo}=f5jOwI)oY^{0xK"
    "tGvaBrk{Q<4;>Dr`0Eval(FE=-rwe*<|r0Xpgvx6{(Suu@3&+6uBursKFK`u<%f2XV94Y|CHS<|LT<Pv1JS%wHJjZ3G>}mk$Xv>A"
    "2X}73)N>w}ACO&`t~R}+zzxLZNw<?c-V9w9O?2bxGV8}!1hH=?X%_oZc1Kb6sBzhaQP~An+ApYFli=ancjPo*z=f|;k@`Fs2TLtF"
    "d*<RB4`|?{VP+6Ai!vAYsKp!|-|;HC-(q4_4pUBDzDeSqU=RJk=1cvnxZv|oH7n4+gTO1R>D6NWM7H@e&uQq0EEe)k6jC#NYW86u"
    "q+pIL&V5NgyW8a9*Y{Cz6Wy>k<Ssloww#n*oN#A6k*jTWT|u+geC~4ICnHH=D~SI5pt*d@`2d=G<7DVGL*YoS#!XlE&utEuStZ!9"
    "n03#r7gdblYa7{?i@A9TvevVQ0^B%4#>~Cs%v~LDcm42Fnrg;^g%iiR67=>oub&4|w3Fu-1XQ<0J*ptx>1yYyxZy1yZG6wtwA3;v"
    "?&85E_ie7?9rapeNjsKw?s+nAn>3r1#eUvz{j1siN~hC)Frq46N|~FJ@*|3*Z>ByRSHb=k#*=yAyfl*Kt~x=aX8h!xsl}f8wqr3W"
    "(SSxEW+&w>x+&Aq_RnOMR8s$EGEz}HVR)A7*j+wh_f8;6UfhYO|4mh3?#5~$>p6@%NXh3^cX!?3;q>Zi*b5$f8U*c<ugX+9Zg*lT"
    "b3iKyeih_~m?!4A4kO3r>WQ1@oeim%x+gt3-#Nc4%chnz<}6b({FkL`HM@@N>00i_cXxW#Rgjjx1RJ@$$3r=xbsF_W-*Q}?WqG}n"
    "WzoI+EIN)|w=!g%rMzIO-_AdGNqQ0c`8HINifTy>ttPcbmsf|(vE&0e;i41UPGHU#fdy%Yf`?4-cV`3h-Ekn^QQQ*<yL|khG?q?n"
    "hMfJN+In|8;r?R2qGc|v_NS5L-U*M?YeZQzT=0wuHNR6@n08|+ODipkM;=9)K69tiv7+)ep|={&gR(ao(Ob~a>N;wZq|c*CX<gl^"
    "ch~iQ=0}qGY9ucHqMSxQ)xd5Y-wqzi3)g2BjUXnqZGJ-&v^{IzMT>B6p7@A*&o~g%ov(}2qK?DZq}kgqZy4z`AN@TTmDS(lD0m#6"
    "{VR<Tj&ysjNc+`SRoJ<wqKUQ1{^9t^dSjzxYBb3LlC@cm9qIF^?4|Ch-HcR&SlfY<;ZF@7QPO$M2S-|y!tRo*%c5?Qh6T);->f{D"
    "-LgM#n9eX(6XwdcwEd+jh{gbJO?usujy$i!Q_k##?X98_cAoqsrcq*DB5Fz|^FnuZ&`Fc}Ej#MzfnEn&krjlFb>r}|9;tHZo14@v"
    "xP9(KauCY3sc+1wZ<VB?I-?HTal;8aaycvB2UKr0@E4|vqK}j&GdE24uMN}n13#bva;(C0e$U;?#8nA%--uGCb^kRI%qx8Bdm8A2"
    "KKE!Kqj}|q3&|g6b8t}+!YFJGDTWXgvxiF4v3`#o!Mi8@!sk9X&h^#Jy2??hPMF7s%<h|=PRZj`Dl-m43Z9~i*taI}kCKLvPkBVk"
    "u*k8F0$&Q6drIS!e4Z|I)s)i>n6NiU-VfBP4c$1}An{NH8<iyqNOka$8@~%Hcz(Yl8WdMnS9*WwQVj=@UTo;1P<*&><#0Z|rR8XU"
    "X_b`l@JqYoit*u#(I~(6x#Ut3MJ>dGi!<_wMtkc0=>f~G=i=GQEEHTV22@o=Ty9}qmaN?eqyNwY{x&bb)>h{W>pPEAvpDm^Sn9~M"
    "bTOOTJQ%X%TqD1SP%&-KhaNrKpM){>buR9!Ru5@LJ)VD*lcQjzZQoqx4y^8Tr&mUMR>%5q<|6R9njn%t8u@#i1i@Hs8B;hf?2+!u"
    "hf80`R;v;k5IrWBrr@-!JSimA2F=Lol~!i7#Yfp}Y74H$;5APwj#15+VqL08d&tF|N=t)~9)Fj*h5BIU+*h?Tp})GxU)vi#axvZv"
    "X|1QeTp9@JIih%$rxKp_F4IL{;b^3f&4$h+cY9n_S;=95m`w<##Z*{P5CqLn#M~fOXM3v8oY{Ll6jP7f?@3%B#>}S`jjEeHyll4O"
    "RaLAzWZ8tLdxBnP(?U<G_NfAK?%NSHvJ3v8N19~mS-lr9aP1^*pZRP|t5rQ6Efw#N+RAx)yVhPgPjA=TJ33EK?u_&F@+c)uMH3Z;"
    "{8vFtRTQZmioqzdC|t2|43A@Y9K+)n9>?%FhQ~2Hj^S|(k7M{}IEG(7gzvH+E3qj~;&BrH%b&!DBH5bb$AZ=uqa<Z=R<ebI`-SG%"
    "rEypFo#Gv}-5u_G%(~>XDrZF-3NQdL05AYB0J}E;zuMWp$0c)fbH>1TrxnNa&&UAY<^g{}gQ5&WHQD>}%=5VIsIX%~KbQorU0fje"
    "0Qdm-0Qi8y))ukk09-|`zBC_LNVVgX%s#IP6Er`*5=>xhT@#cZ@ZPA2;9SM<6*0ah1Khru&l-h;kLUP~7kjhuM8z-jK(IK>dfY5W"
    "IfHn5T_q{>Y^S0SdQ{O-c#>ma#mO*!5Tt);&YqU7l#)26H@{`s>Q-$_&KIir-QBI@jNJBCvZqFKX)O1&we_b-Ncpx`!8BERIH$Ap"
    "+2c}TfD?d|3UFdH3dD)g*cmxdw}v@^Ie|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HWIe|HW"
    "Ie|HWIe|HO<>tgFGAG9F%!vVW0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$0&@a$"
    "0&@a$^6Je=tH_+Rc4tmnFefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4Fefl4"
    "Fek6xoV1I~NqcwZqz!Wda{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_Y$a{_bn"
    "n$5{4>fFZXC3Etr-mDv+cVbSmTf?0EIdf8;EnR6=%!}|U@G9^s@G9^s@G9^s@G9^s@G9^sFTksSoq(Neg`EJC0FwZd0Fyi?Cb<I;"
    "0T6jzKqN|<{6AwJ(}?S--OKDS>Sb_}tV_r459X&0hD-DEq<gE@y=5anlKeX2=56{`#eoKh1c=11OeC^pP;?uyT;VRM2g}9d@Qqx>"
    "C%6i@ikIdpmcK~rLqo?P1$+($0|o;I;{_Ou&vgB8iC}!L8}-AT2#oa302lxm02lxm02lxm02lxm02lxm02lxm02lxm02qaDo3<-j"
    "e#tX`eo$JST=%d+EY&wK*&Xi)&OkgsJU~1^JU~2N0r6O=8`z4S+lqzM$uD-;IJFnj+_OIQ#m$8|VKg-lsT!ga!Ti`|qI8F7mZ_&F"
    ";3wuv=E9;pPtzUH8qgYV{TEua4*@R#FP;Q1&SOut`~z42X?)!LVQHYFqJk^OE2x2m?{IQ{#H<Ogo<GNKlBmxfyKXQt3x<=@3~Knu"
    "GAxX!FPN4*&0DSWD5X_@JpV+rLYEQn%CCi2avf2J=Sfr64a23iQBg$zyu1MLGSB1kF|(#eF0I14H0s+lY=`_d*&vVB8<}RUwPIwN"
    "_12DzOmb%!85kKD85kKD85kKD85kKD85kKD85o&2ZDgKoUalj4M1g+bb;7U+))=rdurk$FraX)K-<ls-7*0WIKx%eOYUr`Yt`n+v"
    "bQccPz;D2Bz;D2Bz;D2Bz;D2BerbM#-+Kan1AeoH-yCj<-xQsq2M_AFW<npiqG5(vb5rv-h1+GZYty7xU5d$IePDfHePDf_)A}@x"
    "0_@W?cBXyQt-*c3eZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYOdeZYNw"
    "g8Q^<&BhA%Y1f;L9dRFhYj7WMA8;RVA8;RVA8;RVA8;RVA8;RVpEt^VAb22nAb22nAb8%2-~rFskmo?&ya{<zbX=}xp+P7eFWv12"
    "*4Z1@smRl3kHdK6(qc-FU1z-`>gaOQTuJ}nqB@tPD4C^SvivAcC%a1aqmw>G3-dK2geFH9u{WENW}#VO!>uApYm%Q+VLI0Du_O2e"
    ")zq2C#*j^rO^{8HO^{8HO^{7nl}+2yO8RT{T0Kgkc8FA6FMnEyCWt18rWY)lTI~YS)N1ccG^txdG(j{$G(j{$G(j{$G(j{$G(j{$"
    "G(j{$G(j{$G`(QaG<*1pK`Famde*8FRt$zk$*ac1Y*$V1-EVsPh2$ID{&)pc6mHCed4YL>d4YL>d4YL>d4YL>d4YL>d4YL>d4YL>"
    "d4YL>d4YL>d4YL75A$j^YOPwUxyZblje4uzYVLx0&2A0m1?C0j1?C0j1?C0j1?C0j1?C0j1?H7cd`gYPXns<oMH=a6W5qRn2=(*P"
    "RPrbZ@fUM0UN_cUZ?3uCT64X<=KA59>mSx!|G4J*r#06<udAQ66}YYjjdfLMtgAy~T_qYzwU}#~VX|`UJN_W#{>k}Qb9TB?+(4bs"
    "q~Jab%j}6Cdm}CecYP;}bV_blY-+(E!XUyR!XUyR!XUyR!XUyR!XUyR!XUyRzBYqM#ZS<aIxzbaWN}Tlw9)Ffpa^7Y6%0PGj<Akz"
    "(mEQ;iVGU*4Qi-N2dD*W(iu*f8cIZ|M0y2kYWC%SkM$`?+UAuk*g^xCRfR6|E-RpbNPvMoonz%!Vaf5B4$sv1qq|eF?p-llMy*vd"
    "4wnp<QE%0a!<`te?A9<`FkCQPFkCQPFkCQPFkCQPZ`p7ywgC_>5H1id5H1id5H1id5H1id5H1id5H1id5H1id5H1id5H1id5H1id"
    "5U$-4uF_xBqqmx}bNrLxwO&drbqC0=vi7Sc3ONsL2EJZLBrA7bwP1fPET+>vB&Cd~_GtlXr@x=+)LESsVas64UYji|T9NC$^&UN2"
    "9}Vs2W%Ql}MQ&=lZ)fbS-7a8n?e@;tTO0pECD<F-8`vAz8`vAz8`vAz8`vAz+bd^pIvoYX*~UcQ>~xNq>yD_-VdP-sVB}!rVB}!r"
    "VB}t)ky}Wr8s25v@a7#Bs1B$Os1B$Os1B$Os1B%ZkEkxmMOkhGLGx>$Ud#zy4uJ=O2Z0BH2Z0BH2Z0BH2Z0BH_xc20v(~D8SpLUD"
    "oAp-x!*2fZ(CpR_co29Hco29Hco29Hco29Hc)ymwn|}%Kx7A@2;1A$$pWtsk8LC#<Wzw45aLV*pdL9EJ2qO4qh@i*9l9WSLl#s5U"
    "JDwv?Xxa$Z&F4#_ThW9bGDj5dgUuFQcaBi!+k4q0jJOr}_R6*|@Z{6*Bt#@cBt+zMi%6F3FmmedDuPn|w^};_QT`;NWJy6nsx{_*"
    "eGIwUI4uiQUoyC~c``L{+f>7m$Rno+MiWL8MiWL8MiWN!r;O$a4Q!TBJ1#0$MW$?4OL8Uu8`eClIiV5yN7+2Qe+){wPV^REbnFQ4"
    "fntsI9}0r>Sp;c@K4{UK%<MfHNE4A&OyO3ybRGX*M-JQ`GAX(6)63i4OP)m`_eoGSFuQwIqqE1$`)7MJoGhFyoa{W@olDu=Qu}92"
    "?Zg%UwE(pMwE(rx3~E=ytBL2N2NGG>x6KpsY_HvAQpKW|JP9(ROIpe&+au|W|C6$IrMo+R#Ff!Jl`>Qd(WO=MGQj=NXf$e#+NVYy"
    ";Hn?i8}(0(?E~E0tpRWWZ~<@uZ~<@uZ~<@uZ~<@uZ~<@uaQ6mq`|MF0+=|l{h+T+Xh+T+Xh+T+Xh~52*-Lz8lPG(fuayQ4lJlS|n"
    "8##RMc71PIUDCMVs?mg=@YR=M`VxPkDugeD@0$_6D{alAI;J5^9Tmv(=n)DS3K$9)3K$Cb`4#Y{pm#kPhS`PLh1rGKh1rGKh1uP+"
    "*{w?K_yE2Dz5u=ezMBExe4j|ikeej<rLl6VJ?Xi#jdQY2w&$%7sJ?M8`OH;kbocb>0<qsVZ6_t%?=wdfHQB!|Qk^|CZDE5b4ZqFw"
    "!oHrb*L9uHd8X&vf~H=v`ta-tyO<;@`gpQkfliK2j!ypSJNftTe|-NxsGut8"
)
# END_BUILTIN_PLAYER_SETTINGS


class FormatError(ValueError):
    pass


class Reader:
    def __init__(self, data: bytes, endian: str = ">"):
        self.data = data
        self.pos = 0
        self.endian = endian

    def read(self, size: int) -> bytes:
        if size < 0 or self.pos + size > len(self.data):
            raise FormatError(f"truncated data at offset 0x{self.pos:X}")
        result = self.data[self.pos : self.pos + size]
        self.pos += size
        return result

    def number(self, fmt: str):
        return struct.unpack(self.endian + fmt, self.read(struct.calcsize(fmt)))[0]

    def cstring(self) -> str:
        end = self.data.find(b"\0", self.pos)
        if end < 0:
            raise FormatError("unterminated string")
        value = self.read(end - self.pos).decode("utf-8")
        self.read(1)
        return value

    def align(self, alignment: int = 4):
        self.read((-self.pos) % alignment)

    def count(self, maximum: int = 1_000_000) -> int:
        count = self.number("i")
        if not 0 <= count <= maximum:
            raise FormatError(f"invalid array count: {count}")
        return count


def decompress_lz4(data: bytes, expected_size: int) -> bytes:
    """Decode a raw LZ4 block, including overlapping match copies."""
    source = Reader(data, "<")
    output = bytearray()

    def length(initial):
        result = initial
        if initial == 15:
            while True:
                value = source.number("B")
                result += value
                if value != 255:
                    break
        return result

    while source.pos < len(data):
        token = source.number("B")
        literals = length(token >> 4)
        if len(output) + literals > expected_size:
            raise FormatError("LZ4 literal exceeds output size")
        output.extend(source.read(literals))
        if source.pos == len(data):
            break
        distance = source.number("H")
        if distance == 0 or distance > len(output):
            raise FormatError("invalid LZ4 match distance")
        match_size = length(token & 15) + 4
        if len(output) + match_size > expected_size:
            raise FormatError("LZ4 match exceeds output size")
        # Copy in chunks no larger than the distance so overlap repeats correctly.
        while match_size:
            chunk = min(distance, match_size)
            start = len(output) - distance
            output.extend(output[start : start + chunk])
            match_size -= chunk
    if len(output) != expected_size:
        raise FormatError("LZ4 decompressed length mismatch")
    return bytes(output)


def decompress(data: bytes, size: int, flags: int) -> bytes:
    if not 0 <= size <= 256 << 20:
        raise FormatError("unreasonable decompressed block size")
    mode = flags & 63
    if mode == 0:
        result = data
    elif mode in (2, 3):
        result = decompress_lz4(data, size)
    elif mode == 1:
        try:
            result = lzma.decompress(data, format=lzma.FORMAT_ALONE)
        except lzma.LZMAError:
            if len(data) < 5 or data[0] >= 225:
                raise FormatError("invalid Unity LZMA properties")
            properties = data[0]
            filters = [
                {
                    "id": lzma.FILTER_LZMA1,
                    "dict_size": int.from_bytes(data[1:5], "little"),
                    "lc": properties % 9,
                    "lp": properties // 9 % 5,
                    "pb": properties // 45,
                }
            ]
            result = lzma.decompress(data[5:], format=lzma.FORMAT_RAW, filters=filters)
    else:
        raise FormatError(f"unsupported UnityFS compression mode: {mode}")
    if len(result) != size:
        raise FormatError("decompressed block length mismatch")
    return result


@dataclass
class BundleNode:
    name: str
    offset: int
    size: int
    flags: int


class Bundle:
    def __init__(self, path: Path, stream=None, file_size=None):
        self.path = path
        self.stream = stream if stream is not None else path.open("rb")
        try:
            self.file_size = file_size if file_size is not None else path.stat().st_size
            prefix = self.stream.read(4096)
            self.encrypted = not prefix.startswith(b"UnityFS\0")
            self.prefix = (
                bytes(
                    ((value ^ KEY[index & 255]) - index) & 255 for index, value in enumerate(prefix)
                )
                if self.encrypted
                else prefix
            )
            if not self.prefix.startswith(b"UnityFS\0"):
                raise FormatError(
                    "input is neither plain UnityFS nor the supported encrypted bundle"
                )
            header = Reader(self.prefix)
            header.cstring()
            self.format = header.number("I")
            if self.format not in (6, 7, 8):
                raise FormatError(f"unsupported UnityFS format: {self.format}")
            self.generation = header.cstring()
            self.unity_version = header.cstring()
            declared_size = header.number("Q")
            compressed_size = header.number("I")
            info_size = header.number("I")
            flags = header.number("I")
            if declared_size != self.file_size:
                raise FormatError("UnityFS file size does not match the header")
            if self.format >= 7:
                header.align(16)
            info_offset = declared_size - compressed_size if flags & 0x80 else header.pos
            info = Reader(
                decompress(self.read_file(info_offset, compressed_size), info_size, flags)
            )
            info.read(16)
            block_data = [
                (info.number("I"), info.number("I"), info.number("H")) for _ in range(info.count())
            ]
            self.nodes = []
            for _ in range(info.count()):
                offset, size, node_flags = info.number("Q"), info.number("Q"), info.number("I")
                self.nodes.append(BundleNode(info.cstring(), offset, size, node_flags))
            physical = header.pos if flags & 0x80 else info_offset + compressed_size
            if flags & 0x200:
                physical = (physical + 15) // 16 * 16
            logical = 0
            self.blocks = []
            for unpacked, packed, block_flags in block_data:
                if physical + packed > self.file_size:
                    raise FormatError("UnityFS block extends beyond the file")
                self.blocks.append((logical, unpacked, physical, packed, block_flags))
                logical += unpacked
                physical += packed
            self.logical_size = logical
            if any(node.offset + node.size > logical for node in self.nodes):
                raise FormatError("UnityFS directory node exceeds the block stream")
            self.cache = OrderedDict()
        except BaseException:
            self.stream.close()
            raise

    def close(self):
        self.stream.close()

    def read_file(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.file_size:
            raise FormatError("invalid file range")
        self.stream.seek(offset)
        result = self.stream.read(size)
        if len(result) != size:
            raise FormatError("truncated UnityFS file")
        if offset < len(self.prefix):
            overlap = min(size, len(self.prefix) - offset)
            result = self.prefix[offset : offset + overlap] + result[overlap:]
        return result

    def read(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.logical_size:
            raise FormatError("invalid UnityFS virtual range")
        result = bytearray()
        end = offset + size
        for index, (start, length, physical, packed, flags) in enumerate(self.blocks):
            if start + length <= offset:
                continue
            if start >= end:
                break
            if index not in self.cache:
                self.cache[index] = decompress(self.read_file(physical, packed), length, flags)
                while len(self.cache) > 4:
                    self.cache.popitem(last=False)
            block = self.cache[index]
            result.extend(block[max(0, offset - start) : min(length, end - start)])
        if len(result) != size:
            raise FormatError("UnityFS virtual read was incomplete")
        return bytes(result)


class SerializedAsset:
    """Expose a standalone serialized asset through the same bounded reader."""

    def __init__(self, stream, size):
        self.stream = stream
        self.size = size
        self.encrypted = False
        self.nodes = [BundleNode("globalgamemanagers", 0, size, 0)]

    def read(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.size:
            raise FormatError("invalid serialized-file range")
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise FormatError("truncated serialized asset")
        return data

    def close(self):
        self.stream.close()


def asset_reader(source, stream, size):
    prefix = stream.read(20)
    stream.seek(0)
    if len(prefix) == 20:
        metadata, length, version, offset = struct.unpack(">4I", prefix[:16])
        if (
            17 <= version <= 22
            and prefix[16] in (0, 1)
            and prefix[17:20] == b"\0\0\0"
            and (version == 22 or (length == size and 20 <= offset <= size))
            and 0 < metadata <= 16 << 20
        ):
            return SerializedAsset(stream, size)
    return Bundle(source, stream, size)


@contextmanager
def archive_asset(package):
    for basename in ASSET_NAMES:
        members = [
            info
            for info in package.infolist()
            if info.filename.replace("\\", "/").split("/")[-1] == basename
        ]
        if members:
            if len(members) != 1:
                raise FormatError(f"archive contains multiple {basename} assets")
            info = members[0]
            with package.open(info) as stream:
                yield stream, info.file_size, info.filename
            return
    for info in package.infolist():
        if not info.filename.lower().endswith(".apk"):
            continue
        # Nested APKs need random access. Spill large ones to a temporary file.
        with tempfile.SpooledTemporaryFile(max_size=8 << 20) as nested:
            with package.open(info) as source:
                shutil.copyfileobj(source, nested)
            nested.seek(0)
            with zipfile.ZipFile(nested) as apk:
                if not any(n.split("/")[-1] in ASSET_NAMES for n in apk.namelist()):
                    continue
                with archive_asset(apk) as (stream, size, member):
                    yield stream, size, info.filename + "!" + member
                return
    raise FormatError("archive contains no data.unity3d or globalgamemanagers asset")


def package_metadata(package):
    plists = [
        name
        for name in package.namelist()
        if name.startswith("Payload/") and name.count("/") == 2 and name.endswith(".app/Info.plist")
    ]
    if not plists:
        return {}
    if len(plists) > 1:
        raise FormatError("archive contains multiple application Info.plist files")
    name = plists[0]
    try:
        with package.open(name) as stream:
            info = plistlib.load(stream)
    except (plistlib.InvalidFileException, ValueError) as error:
        raise FormatError(f"invalid application Info.plist: {error}") from error
    version = info.get("CFBundleShortVersionString")
    if not isinstance(version, str) or not version:
        raise FormatError("application Info.plist has no package version")
    return {"version": version, "build": info.get("CFBundleVersion"), "source": name}


@contextmanager
def open_asset(source):
    if source.suffix.lower() in ARCHIVE_SUFFIXES:
        with zipfile.ZipFile(source) as package:
            with archive_asset(package) as (stream, size, member):
                with closing(asset_reader(source, stream, size)) as container:
                    yield container, f"{source}!{member}", package_metadata(package)
    else:
        with source.open("rb") as stream:
            with closing(asset_reader(source, stream, source.stat().st_size)) as container:
                yield container, str(source), {}


def read_player_settings(bundle: Bundle, node: BundleNode):
    header = Reader(bundle.read(node.offset, min(64, node.size)))
    metadata_size, file_size, version, data_offset = (header.number("I") for _ in range(4))
    endian = header.number("B")
    header.read(3)
    if endian not in (0, 1):
        raise FormatError("invalid serialized-file endianness")
    if not 17 <= version <= 22:
        raise FormatError(f"unsupported serialized-file format: {version}")
    if version >= 22:
        metadata_size, file_size, data_offset = (
            header.number("I"),
            header.number("Q"),
            header.number("Q"),
        )
        header.read(8)
    if file_size > node.size or metadata_size > 16 << 20 or header.pos + metadata_size > node.size:
        raise FormatError("invalid serialized-file header")
    reader = Reader(
        bundle.read(node.offset + header.pos, metadata_size), "<" if endian == 0 else ">"
    )
    engine = reader.cstring()
    platform = reader.number("i")
    has_type_tree = reader.number("B") != 0
    types = []
    for _ in range(reader.count(10000)):
        class_id = reader.number("i")
        reader.read(1)  # stripped-type flag
        reader.number("h")  # script type index
        if class_id == 114:
            reader.read(16)
        type_hash = reader.read(16).hex()
        if has_type_tree:
            nodes, strings = reader.count(), reader.count(16 << 20)
            reader.read(nodes * (32 if version >= 19 else 24) + strings)
        if version >= 21 and has_type_tree:
            reader.read(reader.count() * 4)
        types.append((class_id, type_hash))
    objects = []
    for _ in range(reader.count()):
        reader.align()
        path_id = reader.number("q")
        start = reader.number("Q" if version >= 22 else "I")
        size = reader.number("I")
        type_index = reader.number("i")
        if not 0 <= type_index < len(types):
            raise FormatError("invalid serialized object type")
        if types[type_index][0] == 129:
            objects.append((path_id, start, size, types[type_index][1]))
    if len(objects) != 1:
        raise FormatError(
            f"expected one PlayerSettings object in {node.name}, found {len(objects)}"
        )
    path_id, start, size, type_hash = objects[0]
    if size > 16 << 20 or data_offset + start + size > node.size:
        raise FormatError("PlayerSettings object range is invalid")
    data = bundle.read(node.offset + data_offset + start, size)
    return data, engine, platform, path_id, type_hash, reader.endian


PRIMITIVES = {
    "bool": "?",
    "char": "B",
    "UInt8": "B",
    "SInt8": "b",
    "short": "h",
    "SInt16": "h",
    "unsigned short": "H",
    "UInt16": "H",
    "int": "i",
    "SInt32": "i",
    "unsigned int": "I",
    "UInt32": "I",
    "SInt64": "q",
    "long long": "q",
    "UInt64": "Q",
    "unsigned long long": "Q",
    "float": "f",
    "double": "d",
}


def read_field(reader: Reader, node):
    type_name, name, byte_size, aligned, children = node
    if type_name == "string":
        value = reader.read(reader.count(1 << 20)).decode("utf-8")
        reader.align()
    elif type_name in PRIMITIVES:
        value = reader.number(PRIMITIVES[type_name])
    elif type_name == "Array":
        count = reader.count(100000)
        if len(children) != 2:
            raise FormatError(f"invalid array schema: {name}")
        value = [read_field(reader, children[1]) for _ in range(count)]
    elif children:
        if len(children) == 1 and children[0][0] == "Array":
            value = read_field(reader, children[0])
            if type_name == "map":
                value = {str(item["first"]): item["second"] for item in value}
        else:
            value = {child[1]: read_field(reader, child) for child in children}
    elif byte_size == 0:
        value = {}  # Older layouts contain empty structures such as DeviceNone.
    else:
        raise FormatError(
            f"unsupported PlayerSettings field type: {type_name} ({name}, {byte_size})"
        )
    if aligned:
        reader.align()
    return value


@cache
def settings_profiles():
    return json.loads(zlib.decompress(base64.b85decode(SCHEMA_DATA)))


def settings_profile(engine):
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", engine)
    if not match:
        raise FormatError(f"unrecognized Unity version: {engine}")
    version = tuple(map(int, match.groups()))
    choices = [
        profile
        for profile in settings_profiles()
        if tuple(profile["version"][:2]) == version[:2] and tuple(profile["version"]) <= version
    ]
    if not choices:
        raise FormatError(f"no built-in PlayerSettings layout for Unity {engine}")
    return max(choices, key=lambda item: tuple(item["version"]))


def parse_settings(data: bytes, engine: str, endian: str):
    profile = settings_profile(engine)
    reader = Reader(data, endian)
    settings = read_field(reader, profile["schema"])
    trailing = data[reader.pos :]
    if trailing and (len(trailing) > 4 or any(trailing)):
        raise FormatError(
            f"PlayerSettings layout {profile['source']} consumed {reader.pos}/{len(data)} bytes"
        )
    if not isinstance(settings.get("bundleVersion"), str) or not settings["bundleVersion"]:
        raise FormatError("PlayerSettings has no nonempty bundleVersion")
    return settings, profile["source"]


def resolve_input(path: Path) -> Path:
    path = path.resolve()
    if path.is_dir():
        candidates = [
            path / folder / name
            for folder in ("", "zombsroyale_Data", "Data", "assets/bin/Data")
            for name in ASSET_NAMES
        ]
    elif path.suffix.lower() == ".exe":
        candidates = [path.parent / "zombsroyale_Data/data.unity3d"]
    else:
        candidates = [path]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    if path.is_dir():
        archives = [
            p for p in path.iterdir() if p.is_file() and p.suffix.lower() in ARCHIVE_SUFFIXES
        ]
        if len(archives) == 1:
            return archives[0]
        if len(archives) > 1:
            raise FormatError(f"multiple archives in {path}; specify one archive")
    raise FormatError(f"Unity version asset not found for input: {path}")


def find_version(path: Path):
    source = resolve_input(path)
    with open_asset(source) as (bundle, source_name, package_info):
        candidates = [
            node
            for node in bundle.nodes
            if node.name.replace("\\", "/").split("/")[-1] == "globalgamemanagers"
        ]
        if len(candidates) != 1:
            raise FormatError("expected one globalgamemanagers file in the bundle")
        node = candidates[0]
        data, engine, platform, path_id, type_hash, endian = read_player_settings(bundle, node)
        settings, schema = parse_settings(data, engine, endian)
        result = {
            "gameVersion": package_info.get("version", settings["bundleVersion"]),
            "bundleVersion": settings["bundleVersion"],
            "unityVersion": engine,
            "companyName": settings.get("companyName"),
            "productName": settings.get("productName"),
            "versionFields": {
                key: value
                for key, value in settings.items()
                if "version" in key.lower() or "buildnumber" in key.lower()
            },
            "encrypted": bundle.encrypted,
            "source": source_name,
            "asset": {
                "file": node.name,
                "pathID": path_id,
                "classID": 129,
                "typeHash": type_hash,
                "targetPlatform": platform,
                "schema": schema,
            },
        }
        if package_info:
            result["package"] = package_info
        return result, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=Path("."),
        help="game directory, executable, Unity asset, ZIP, APK, or IPA archive",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="print version information as JSON")
    mode.add_argument("--version-only", action="store_true", help="print only the game version")
    mode.add_argument(
        "--settings", action="store_true", help="print the parsed PlayerSettings Release JSON"
    )
    args = parser.parse_args()
    result, settings = find_version(args.path)
    if args.settings:
        print(json.dumps({"Release": settings}, indent=2))
    elif args.json:
        print(json.dumps(result, indent=2))
    elif args.version_only:
        print(result["gameVersion"])
    else:
        print(f"Game version: {result['gameVersion']}")
        print(f"Unity version: {result['unityVersion']}")
        print(f"Product: {result['productName']}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, struct.error, lzma.LZMAError, zipfile.BadZipFile) as error:
        print(f"[versionfinder] error: {error}", file=sys.stderr)
        raise SystemExit(1)
