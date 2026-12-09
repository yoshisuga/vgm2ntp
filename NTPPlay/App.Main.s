; App.Main.s - NTPPlay: pick a NinjaTracker+ song from a list and play it
;
; Lists the .ntp files in the application's folder (prefix 9:, up to 16), using
; the song name stored in each file's header. 1-9 / A-G loads the song into a
; locked handle and hands it to NinjaTrackerPlus (NTPprepare / NTPplay); any key
; stops it and goes back to the list. Esc or Q quits.
;
; With a LOGO.PIC (a $C1 super hi-res screen made by mklogo.py) in the same folder
; and no more than GFXMAX songs, the screens are drawn on super hi-res under the
; logo with QuickDraw II's system font; otherwise on the 40-column text page.
; While a song plays on that screen, a driving scene (App.Scene.s, made by
; mkscene.py) replaces the logo: the road moves by palette cycling and the car
; weaves left and right.

            REL
            DSK   MAINSEG

            use   Misc.Macs
            use   Util.Macs
            use   EDS.GSOS.Macs
            use   Mem.Macs

            mx    %00

NinjaTrackerPlus EXT                   ; entry jump table in the player segment

; direct page scratch (our own direct page from GS/OS)
dpPtr       equ   0                    ; long pointer to the loaded song
dpStr       equ   4                    ; long pointer to a string to print
dpInfo      equ   8                    ; long pointer to the player's songinfo

KBD         equ   $E0C000
KBDSTRB     equ   $E0C010
NEWVIDEO    equ   $E0C029
BORDER      equ   $E0C034
CLR80VID    equ   $E0C00C
TXTSET      equ   $E0C051
TXTPAGE1    equ   $E0C054
TEXTBASE    equ   $E00400

MAXSONGS    equ   16
NAMESIZE    equ   34                   ; per file name: length word + 32 chars
DISPSIZE    equ   32                   ; per display name: 31 chars + 0

; 40-column text rows used (row base offsets in the text page)
ROW1        equ   $080
ROW3        equ   $180
ROW5        equ   $280
ROW7        equ   $380
ROW9        equ   $0A8
ROW11       equ   $1A8
ROW13       equ   $2A8
ROW22       equ   $350

LOGOH       equ   80                   ; lines the logo takes (mklogo.py LOGO_LINES)
GFXMAX      equ   10                   ; most songs the logo screen has rows for
QRLEFT      equ   254                  ; QR code corner (mklogo.py QR_LEFT / QR_TOP)
QRTOP       equ   134

Main
            phk
            plb

            bra   :start
            dfb   $AA,$BB,$CC,$DD

:start
            sta   MyUserId
            tdc
            sta   MyDirectPage

            _MTStartUp

            sep   #$20
            ldal  BORDER
            sta   SavedBorder
            rep   #$20

            jsr   TextScreen
            jsr   ShowIntro            ; INTRO.TXT, if the disk has one
            bcc   :scan
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print
            ldx   #ROW3+2
            lda   #ScanStr
            jsr   Print
:scan       jsr   ScanSongs
            jsr   ReadNames
            jsr   LoadByline
            lda   IntroShown
            beq   :logo
            jsr   IntroWait
:logo       jsr   TryLogo
            jsr   SoundEntry           ; a list entry for INTRO.SND, if there is room
            jsr   IntroSound           ; INTRO.SND, if the disk has one

; ------------------------------------------------------------------
; Menu: list the songs and wait for a choice
Menu
            tsc
            sta   MenuSP
            stz   PlayMode
            lda   SceneOn              ; the scene drew over the logo: reload it
            beq   :logo
            stz   SceneOn
            jsr   LoadPic
:logo
            jsr   RestoreBorder
            jsr   TextScreen
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print

            lda   SongCount
            bne   :list
            ldx   #ROW3+2
            lda   #NoSongsStr
            jsr   Print
            ldx   #ROW22+2
            lda   #KeyStr
            jsr   Print
            jsr   WaitKey
            jmp   Quit

:list
            ldx   #ROW3+2
            lda   #ChooseStr
            jsr   Print
            stz   MenuI
:row
            lda   MenuI                ; text offset of row 5 + i
            clc
            adc   #5
            asl
            tax
            lda   RowOffs,x
            sta   RowPos
            inc
            inc
            tax
            ldy   MenuI
            lda   KeyChars,y
            and   #$00FF
            jsr   PutChar
            lda   RowPos
            clc
            adc   #4
            tax
            lda   MenuI
            asl
            asl
            asl
            asl
            asl
            clc
            adc   #DispNames
            jsr   Print
            inc   MenuI
            lda   MenuI
            cmp   SongCount
            bcc   :row
            lda   SndEntry             ; then the intro sound, under its label
            beq   :nosnd
            jsr   ShowSndEntry
:nosnd
            jsr   ShowByline
            ldx   #ROW22+2
            lda   #MenuKeyStr
            jsr   Print

:key
            jsr   WaitKey
            cmp   #$1B                 ; Esc
            beq   :quit
            cmp   #'Q'
            beq   :quit
            cmp   #'q'
            beq   :quit
            cmp   #'1'
            bcc   :key
            cmp   #'9'+1
            bcc   :digit
            and   #$DF                 ; letters: upper case
            cmp   #'A'
            bcc   :key
            cmp   #'G'+1
            bcs   :key
            sec
            sbc   #'A'-9
            bra   :chk
:digit      sec
            sbc   #'1'
:chk        cmp   SongCount
            bcc   :song
            bne   :key                 ; the key after the last song: the intro sound
            lda   SndEntry
            beq   :key
            jsr   IntroSound
            jmp   :key
:song       sta   CurSong
            jmp   PlaySong
:quit       jmp   Quit

; WaitKey: wait for a key press, return its ASCII code (bit 7 clear) in A
WaitKey
            sep   #$20
            stal  KBDSTRB              ; forget any earlier key
            rep   #$20
:wait       ldal  KBD
            bit   #$0080
            beq   :wait
            stal  KBDSTRB
            and   #$007F
            rts

; ------------------------------------------------------------------
; PlaySong: load song CurSong, play it until a key is pressed, back to Menu
PlaySong
            stz   SongHandle
            stz   SongHandle+2
            lda   GfxMode              ; text rows go under the scene
            sta   PlayMode
            jsr   TextScreen
            ldx   #ROW1+2
            lda   #TitleStr
            jsr   Print
            ldx   #ROW3+2
            lda   #LoadingStr
            jsr   Print
            lda   CurSong
            jsr   BuildPath

; ---- open the song and find its size
            _OpenGS OpenRec
            bcc   :opened
            sta   ErrCode
            lda   #ErrOpenStr
            jmp   Fail
:opened
            lda   OpenRef
            sta   EofRef
            sta   ReadRef
            sta   CloseRef
            _GetEOFGS EofRec
            bcc   :gotEof
            sta   ErrCode
            lda   #ErrReadStr
            jmp   CloseFail
:gotEof

; ---- allocate a locked, fixed block for the whole file
            PushLong #0                ; result space
            PushLong EofVal            ; size
            PushWord MyUserId
            PushWord #$C008            ; locked + fixed + not in special memory
                                       ; (banks $00/$01/$E0/$E1: under the Finder the
                                       ; text page can be free and the song would land
                                       ; on the screen we draw on)
            PushLong #0                ; no location requirement
            _NewHandle
            bcc   :gotMem
            sta   ErrCode
            pla
            pla
            lda   #ErrMemStr
            jmp   CloseFail
:gotMem
            pla
            sta   SongHandle
            pla
            sta   SongHandle+2

            lda   SongHandle           ; dereference the handle
            sta   dpPtr
            lda   SongHandle+2
            sta   dpPtr+2
            ldy   #2
            lda   [dpPtr],y
            tax
            lda   [dpPtr]
            sta   dpPtr
            stx   dpPtr+2
            sta   ReadBuf
            stx   ReadBuf+2
            lda   EofVal
            sta   ReadReq
            lda   EofVal+2
            sta   ReadReq+2

            _ReadGS ReadRec
            bcc   :read
            sta   ErrCode
            lda   #ErrReadStr
            jmp   CloseFail
:read
            _CloseGS CloseRec

; ---- show the song name stored in the NTP header (byte 9 = length)
            ldx   #ROW3+2
            lda   #BlankStr
            jsr   Print
            jsr   ShowSongName

; ---- start the player
            ldx   dpPtr                ; X = address low word
            ldy   dpPtr+2              ; Y = address high word
            lda   #0                   ; normal 2-oscillator tracks
            jsl   NinjaTrackerPlus     ; NTPprepare
            rep   #$30                 ; player may return with 8-bit registers
            bcc   :prepared
            and   #$00FF
            sta   ErrCode
            lda   #ErrPrepStr
            jmp   Fail
:prepared
            lda   #0                   ; loop the song
            jsl   NinjaTrackerPlus+3   ; NTPplay
            rep   #$30                 ; player may return with 8-bit registers
            lda   GfxMode
            beq   :noscene
            jsr   SongPic              ; the song's own picture, if it has one
            bcc   :noscene
            lda   HasScene             ; else the driving scene, if LOGO.PIC asks for it
            beq   :noscene
            jsr   SceneStart
:noscene

            ldx   #ROW7+2
            lda   #PlayingStr
            jsr   Print
            ldx   #ROW11+2             ; where the song sits in memory
            lda   #LoadedStr
            jsr   Print
            ldx   #ROW11+13
            lda   dpPtr+2
            jsr   PrintHex
            ldx   #ROW11+16
            lda   dpPtr
            jsr   PrintHex4
            ldx   #ROW22+2
            lda   #BackStr
            jsr   Print
            jsr   SongInfo             ; e.g. the composer

; ---- show position until a key is pressed
            ldx   #ROW9+2
            lda   #PosStr
            jsr   Print
            lda   #$FFFF
            sta   ShownPos
            sta   ShownPat
            sep   #$20                 ; forget any key pressed before this point
            stal  KBDSTRB
            rep   #$20
:loop
            lda   SceneOn
            cmp   #1                   ; 2: a still picture, nothing to animate
            bne   :nowait
            jsr   WaitFrame
            jsr   SceneTick
:nowait
            jsl   NinjaTrackerPlus+18  ; NTPgetsongpos: X/Y = pointer to songinfo
            rep   #$30                 ; player may return with 8-bit registers
            stx   dpInfo               ; songinfo: +2 pattern number, +4 song position
            sty   dpInfo+2
            ldy   #2
            lda   [dpInfo],y
            sta   CurPattern
            ldy   #4
            lda   [dpInfo],y
            sta   CurPos
            cmp   ShownPos             ; redraw when the position or the pattern changes
            bne   :show                ; (the pattern is only right after the first tick)
            lda   CurPattern
            cmp   ShownPat
            beq   :keychk
:show       lda   CurPattern
            sta   ShownPat
            lda   CurPos
            sta   ShownPos
            ldx   #ROW9+12
            jsr   PrintHex
            ldx   #ROW9+25
            lda   CurPattern
            jsr   PrintHex
:keychk     ldal  KBD
            bit   #$0080
            beq   :loop
            stal  KBDSTRB

            jsl   NinjaTrackerPlus+6   ; NTPstop
            rep   #$30                 ; player may return with 8-bit registers

            jsr   FreeSong
            lda   MenuSP
            tcs
            jmp   Menu

; FreeSong: dispose of the loaded song, if any
FreeSong
            lda   SongHandle
            ora   SongHandle+2
            beq   :none
            PushLong SongHandle
            _DisposeHandle
            stz   SongHandle
            stz   SongHandle+2
:none       rts

; ---- error paths: show message + code, wait for a key, back to the list
CloseFail
            pha
            _CloseGS CloseRec
            pla
Fail
            ldx   #ROW5+2
            jsr   Print
            ldx   #ROW7+2
            lda   #ErrCodeStr
            jsr   Print
            ldx   #ROW7+14
            lda   ErrCode
            jsr   PrintHex4
            ldx   #ROW22+2
            lda   #BackStr
            jsr   Print
            sep   #$20
            ldal  BORDER               ; red border (the high bits are the clock's)
            and   #$F0
            ora   #$01
            stal  BORDER
            rep   #$20
            jsr   WaitKey
            jsr   FreeSong
            lda   MenuSP
            tcs
            jmp   Menu

Quit
            jsr   RestoreBorder
            jsr   EndGfx
            _QuitGS QuitRec

; RestoreBorder: put back the border colour NTPPlay started with
RestoreBorder
            sep   #$20
            ldal  BORDER
            and   #$F0
            sta   BorderTmp
            lda   SavedBorder
            and   #$0F
            ora   BorderTmp
            stal  BORDER
            rep   #$20
            rts

; ------------------------------------------------------------------
; ScanSongs: collect the names of the .ntp files in 9: into FileNames
ScanSongs
            stz   SongCount
            _OpenGS DirOpenRec
            bcc   :opened
            rts
:opened
            lda   DirOpenRef
            sta   DirEntRef
            sta   DirCloseRef
:next
            lda   #1                   ; step to the next entry
            sta   DirBase
            sta   DirDisp
            lda   #DIRBUFSIZE
            sta   DirNameBuf
            _GetDirEntryGS DirEntRec
            bcs   :done
            lda   DirNameLen
            cmp   #5                   ; at least "x.ntp"
            bcc   :next
            cmp   #33
            bcs   :next
            tax
            sep   #$20
            mx    %10
            lda   DirNameChars-4,x
            cmp   #'.'
            bne   :skip
            lda   DirNameChars-3,x
            and   #$DF
            cmp   #'N'
            bne   :skip
            lda   DirNameChars-2,x
            and   #$DF
            cmp   #'T'
            bne   :skip
            lda   DirNameChars-1,x
            and   #$DF
            cmp   #'P'
            bne   :skip
            rep   #$20
            mx    %00
            lda   SongCount
            jsr   Mul34
            tay
            lda   DirNameLen
            sta   FileNames,y
            ldx   #0
            sep   #$20
            mx    %10
:cp         lda   DirNameChars,x
            sta   FileNames+2,y
            iny
            inx
            cpx   DirNameLen
            bcc   :cp
            rep   #$20
            mx    %00
            inc   SongCount
            lda   SongCount
            cmp   #MAXSONGS
            bcs   :done
            jmp   :next
:skip       rep   #$20
            mx    %00
            jmp   :next
:done
            _CloseGS DirCloseRec
            rts

; ReadNames: fill DispNames with each song's name from its NTP header
; (or its file name if the header can't be read)
ReadNames
            stz   NameI
:loop
            lda   NameI
            cmp   SongCount
            bcc   :go
            rts
:go
            jsr   BuildPath
            lda   NameI
            asl
            asl
            asl
            asl
            asl
            sta   DestOff
            _OpenGS OpenRec
            bcs   :file
            lda   OpenRef
            sta   HdrRef
            sta   CloseRef
            _ReadGS HdrRec
            php
            _CloseGS CloseRec
            plp
            bcs   :file
            lda   HdrXfer
            cmp   #11
            bcc   :file
            lda   HdrBuf+9
            and   #$00FF
            beq   :file
            cmp   #DISPSIZE
            bcc   :len1
            lda   #DISPSIZE-1
:len1       sta   CopyLen
            bra   :copy
:file                                  ; fall back to the file name
            lda   NameI
            jsr   Mul34
            tax
            lda   FileNames,x
            cmp   #DISPSIZE
            bcc   :len2
            lda   #DISPSIZE-1
:len2       sta   CopyLen
            ldy   #0
            sep   #$20
            mx    %10
:fc         lda   FileNames+2,x
            sta   HdrBuf+10,y
            inx
            iny
            cpy   CopyLen
            bcc   :fc
            rep   #$20
            mx    %00
:copy
            ldx   #0
            ldy   DestOff
            sep   #$20
            mx    %10
:ch         lda   HdrBuf+10,x
            and   #$7F
            cmp   #$20
            bcs   :ok
            lda   #' '
:ok         sta   DispNames,y
            inx
            iny
            cpx   CopyLen
            bcc   :ch
            lda   #0
            sta   DispNames,y
            rep   #$20
            mx    %00
            inc   NameI
            jmp   :loop

; BuildPath: A = song index; PathBuf = "9:" + its file name
BuildPath
            jsr   Mul34
            tax
            lda   FileNames,x
            sta   CopyLen
            clc
            adc   #2
            sta   PathLen
            ldy   #0
            sep   #$20
            mx    %10
:c          lda   FileNames+2,x
            sta   PathChars+2,y
            inx
            iny
            cpy   CopyLen
            bcc   :c
            rep   #$20
            mx    %00
            rts

; Mul34: A = A * NAMESIZE
Mul34
            sta   MulTmp
            asl
            asl
            asl
            asl
            asl
            clc
            adc   MulTmp
            adc   MulTmp
            rts

; ------------------------------------------------------------------
; TextScreen: switch to the 40-column text page and clear it
TextScreen
            lda   GfxMode
            beq   :text
            lda   HasQR
            bne   :qr
            PushWord MyBank
            PushWord #TextRect
            Tool  $5504                ; EraseRect
            rts
:qr         PushWord MyBank            ; leave the QR code's corner alone
            PushWord #TextRectL
            Tool  $5504
            PushWord MyBank
            PushWord #TextRectR
            Tool  $5504
            lda   #CaptionStr1
            ldx   #CAPTION1
            jsr   DrawCentred
            lda   #CaptionStr2
            ldx   #CAPTION2
            jmp   DrawCentred
:text
            sep   #$20
            ldal  NEWVIDEO
            and   #$7F                 ; super hi-res off
            stal  NEWVIDEO
            lda   #0
            stal  CLR80VID
            stal  TXTSET
            stal  TXTPAGE1
            rep   #$20
            lda   #$A0A0               ; inverse-free spaces
            ldx   #0
:clr        stal  TEXTBASE,x
            inx
            inx
            cpx   #$400
            bcc   :clr
            rts

; Print: A = address (in this bank) of a 0-terminated string, X = text page offset
Print
            sta   dpStr
            phb
            phb
            pla
            and   #$00FF
            sta   dpStr+2
            ldy   #0
:ch         lda   [dpStr],y
            and   #$00FF
            beq   :done
            jsr   PutChar
            inx
            iny
            bra   :ch
:done       rts

; PrintHex: A = byte, X = text page offset (prints 2 hex digits)
PrintHex
            pha
            lsr
            lsr
            lsr
            lsr
            jsr   :digit
            pla
:digit      and   #$000F
            tay
            lda   HexDigits,y
            and   #$00FF
            jsr   PutChar
            inx
            rts

; PrintHex4: A = word, X = text page offset
PrintHex4
            pha
            xba
            and   #$00FF
            jsr   PrintHex
            pla
            and   #$00FF
            jmp   PrintHex

; ShowSongName: print the name from the NTP header on row 5
ShowSongName
            ldx   #ROW5+2
            lda   #SongStr
            jsr   Print
            ldy   #9
            lda   [dpPtr],y
            and   #$00FF
            cmp   #30
            bcc   :lenok
            lda   #30
:lenok      clc
            adc   #10
            sta   NameEnd
            ldx   #ROW5+8
            ldy   #10
:nm         cpy   NameEnd
            bcs   :done
            lda   [dpPtr],y
            and   #$007F
            jsr   PutChar
            inx
            iny
            bra   :nm
:done       rts

NameEnd     dw    0                    ; 10 + name length

; ------------------------------------------------------------------
; PutChar: A = character, X = text page offset (40-column layout).
; Keeps X and Y. On the logo screen the text page row/column is mapped to a
; cell under the logo (GfxRowTop) and drawn with QuickDraw II.
PutChar
            pha
            lda   GfxMode
            bne   :gfx
            pla
            ora   #$80
            sep   #$20
            stal  TEXTBASE,x
            rep   #$20
            rts
:gfx        pla
            sta   PcChar
            phx
            phy
            txa                        ; offset = base(row) + col, where rows 0-7,
            and   #$007F               ; 8-15 and 16-23 start at +0, +40 and +80
            ldy   #0                   ; of each 128-byte block
            cmp   #80
            bcc   :g1
            sbc   #80
            ldy   #16
            bra   :g2
:g1         cmp   #40
            bcc   :g2
            sbc   #40
            ldy   #8
:g2         sta   PcCol
            sty   PcRow
            txa
            lsr
            lsr
            lsr
            lsr
            lsr
            lsr
            lsr
            clc
            adc   PcRow
            asl
            tax
            lda   PlayMode
            bne   :play
            lda   GfxRowTop,x
            bra   :top
:play       lda   PlayRowTop,x
:top        bmi   :skip                ; row not shown on this screen
            sta   PcRect               ; top
            clc
            adc   #10
            sta   PcRect+4             ; bottom
            lda   PcCol
            asl
            asl
            asl
            sta   PcRect+2             ; left
            clc
            adc   #8
            sta   PcRect+6             ; right
            PushWord MyBank
            PushWord #PcRect
            Tool  $5504                ; EraseRect
            PushWord PcRect+2          ; h
            lda   PcRect
            clc
            adc   #8                   ; v = baseline
            pha
            Tool  $3A04                ; MoveTo
            PushWord PcChar
            Tool  $A404                ; DrawChar
:skip       ply
            plx
            rts

PcChar      dw    0
PcCol       dw    0
PcRow       dw    0
PcRect      dw    0,0,0,0              ; top, left, bottom, right
TextRect    dw    LOGOH,0,200,320      ; everything under the logo
TextRectL   dw    LOGOH,0,200,QRLEFT-2 ; ... left of the QR code
TextRectR   dw    LOGOH,208,QRTOP,320  ; ... and above it (the caption; song names end at 200)

CAPTION1    equ   QRTOP-17             ; caption baselines, over the QR code
CAPTION2    equ   QRTOP-6
CaptionStr1 asc   'Converted by'
            dfb   0
CaptionStr2 asc   'VGM2NTP'
            dfb   0

; DrawCentred: A = 0-terminated string (this bank), X = baseline; right-aligned
; with the QR code (the caption is wider than the code)
DrawCentred
            sta   DcStr
            stx   DcY
            pha                        ; result space
            PushWord MyBank
            PushWord DcStr
            Tool  $AA04                ; CStringWidth
            pla
            eor   #$FFFF
            sec
            adc   #318                 ; right edge - width
            pha                        ; h
            PushWord DcY               ; v
            Tool  $3A04                ; MoveTo
            PushWord MyBank
            PushWord DcStr
            Tool  $A604                ; DrawCString
            rts

DcStr       dw    0
DcY         dw    0

; top line of each text row's cell on the logo screen ($FFFF: not shown; the
; title row is where the logo is)
GfxRowTop   dw    $FFFF,$FFFF,$FFFF,LOGOH+2
            dw    $FFFF
            dw    LOGOH+14,LOGOH+23,LOGOH+32,LOGOH+41,LOGOH+50  ; rows 5-14: songs
            dw    LOGOH+59,LOGOH+68,LOGOH+77,LOGOH+86,LOGOH+95
            dw    $FFFF,$FFFF,$FFFF,$FFFF,$FFFF,$FFFF,$FFFF
            dw    188,$FFFF            ; row 22: keys

; rows on the playing screen, under the driving scene
PlayRowTop  dw    $FFFF,$FFFF,$FFFF,SCENE_LINES+4
            dw    $FFFF,SCENE_LINES+4,$FFFF,SCENE_LINES+16,$FFFF  ; 5 song, 7 playing
            dw    SCENE_LINES+28,$FFFF,SCENE_LINES+40           ; 9 position, 11 loaded
            dw    $FFFF,SCENE_LINES+56                         ; 13 song info
            dw    $FFFF,$FFFF,$FFFF,$FFFF,$FFFF,$FFFF,$FFFF,$FFFF
            dw    188,$FFFF            ; row 22: keys

; ------------------------------------------------------------------
; ShowIntro: if INTRO.TXT is next to us, show it on the startup text screen in
; place of the title: one line per row from the top (lines end in CR, at most 40
; characters; build.sh --intro centres them). Carry clear if shown.
ShowIntro
            _OpenGS IntroOpenRec
            bcc   :open
            sec
            rts
:open       lda   IntroOpenRef
            sta   IntroReadRef
            sta   CloseRef
            _ReadGS IntroReadRec
            _CloseGS CloseRec
            ldx   IntroXfer
            stz   IntroBuf,x           ; end of text
            stz   IntroRow
            ldx   #0
:line       stx   IntroPtr
:scan       lda   IntroBuf,x
            and   #$00FF
            beq   :last
            cmp   #$0D
            beq   :eol
            inx
            bra   :scan
:eol        sep   #$20
            mx    %10
            lda   #0
            sta   IntroBuf,x
            rep   #$20
            mx    %00
            inx
            phx
            jsr   :print
            plx
            lda   IntroRow
            cmp   #24
            bcc   :line
            bra   :done
:last       jsr   :print
:done       lda   #1
            sta   IntroShown
            clc
            rts
:print      lda   IntroRow
            asl
            tay
            ldx   TextRows,y
            lda   IntroPtr
            clc
            adc   #IntroBuf
            jsr   Print
            inc   IntroRow
            rts

; LoadByline: read the first line of BYLINE.TXT, if there is one (e.g. a copyright)
LoadByline
            stz   HasByline
            _OpenGS BylOpenRec
            bcc   :open
            rts
:open       lda   BylOpenRef
            sta   BylReadRef
            sta   CloseRef
            _ReadGS BylReadRec
            _CloseGS CloseRec
            ldx   BylXfer
            jsr   CutLine
            cpy   #23                  ; at most 22 characters
            bcc   :len
            ldy   #22
:len        sty   BylLen
            tya
            beq   :none
            inc   HasByline
            ldy   #0                   ; keep it: TextLine is used again for songs
:c          lda   TextLine,y
            sta   BylineText,y
            iny
            iny
            cpy   #22
            bcc   :c
            stz   BylineText+22
            ldx   BylLen
            stz   BylineText,x
:none       rts

; CutLine: X = bytes read into the buffer at TextLine; end the text at its first CR
; (or at X); Y = its length
CutLine
            stz   TextLine,x
            ldy   #0
:c          lda   TextLine,y
            and   #$00FF
            beq   :end
            cmp   #$0D
            beq   :end
            cmp   #$0A
            beq   :end
            iny
            bra   :c
:end        sep   #$20
            mx    %10
            lda   #0
            sta   TextLine,y
            rep   #$20
            mx    %00
            rts

; ShowByline: the byline, right-aligned on the "Choose a song:" row
ShowByline
            lda   HasByline
            beq   :done
            lda   #ROW3+39
            sec
            sbc   BylLen
            tax
            lda   #BylineText
            jsr   Print
:done       rts

; SongInfo: if SONG.txt is next to SONG.ntp, show its first line (e.g. "Music: ...")
; on the playing screen, under "Loaded at"
SongInfo
            lda   PathLen              ; "9:NAME.ntp" -> "9:NAME.txt"
            sta   InfoLen
            tax
            ldy   #0
            sep   #$20
            mx    %10
:c          lda   PathChars,y
            sta   InfoChars,y
            iny
            cpy   InfoLen
            bcc   :c
            lda   #'T'
            sta   InfoChars-3,x
            lda   #'X'
            sta   InfoChars-2,x
            lda   #'T'
            sta   InfoChars-1,x
            rep   #$20
            mx    %00
            _OpenGS InfoOpenRec
            bcs   :done
            lda   InfoOpenRef
            sta   BylReadRef
            sta   CloseRef
            _ReadGS BylReadRec
            _CloseGS CloseRec
            ldx   BylXfer
            jsr   CutLine
            cpy   #30                  ; at most 29 characters: the QR code is right of it
            bcc   :short
            sep   #$20
            mx    %10
            lda   #0
            sta   TextLine+29
            rep   #$20
            mx    %00
:short      ldx   #ROW13+2
            lda   #TextLine
            jsr   Print
:done       rts

HasByline   dw    0
BylLen      dw    0
BylineText  ds    26
BylOpenRec  dw    2
BylOpenRef  dw    0
            adrl  BylPath
BylPath     strl  '9:BYLINE.TXT'
BylReadRec  dw    4
BylReadRef  dw    0
            adrl  TextLine
            adrl  64
BylXfer     adrl  0
TextLine    ds    66
InfoOpenRec dw    2
InfoOpenRef dw    0
            adrl  InfoPath
InfoPath
InfoLen     dw    0
InfoChars   ds    34

; IntroSound: if INTRO.SND (an NTP made by mksound.py) is next to us, play it once:
; until the song reaches position 1, a key is pressed, or 10 seconds have passed
IntroSound
            _OpenGS SndOpenRec
            bcc   :open
            rts
:open       lda   SndOpenRef
            sta   EofRef
            sta   ReadRef
            sta   CloseRef
            _GetEOFGS EofRec
            bcs   :close
            PushLong #0                ; result space
            PushLong EofVal
            PushWord MyUserId
            PushWord #$C008            ; locked, fixed, not in special memory (as songs)
            PushLong #0
            _NewHandle
            bcc   :mem
            pla
            pla
:close      _CloseGS CloseRec
            rts
:mem        pla
            sta   SongHandle
            pla
            sta   SongHandle+2
            lda   SongHandle           ; dereference the handle
            sta   dpPtr
            lda   SongHandle+2
            sta   dpPtr+2
            ldy   #2
            lda   [dpPtr],y
            tax
            lda   [dpPtr]
            sta   dpPtr
            stx   dpPtr+2
            sta   ReadBuf
            stx   ReadBuf+2
            lda   EofVal
            sta   ReadReq
            lda   EofVal+2
            sta   ReadReq+2
            _ReadGS ReadRec
            php
            _CloseGS CloseRec
            plp
            bcs   :free
            ldx   dpPtr
            ldy   dpPtr+2
            lda   #0
            jsl   NinjaTrackerPlus     ; NTPprepare
            rep   #$30
            bcs   :free
            lda   #0
            jsl   NinjaTrackerPlus+3   ; NTPplay
            rep   #$30
            lda   #600
            sta   SndWait
            sep   #$20
            stal  KBDSTRB
            rep   #$20
:wait       jsr   WaitFrame
            jsl   NinjaTrackerPlus+18  ; NTPgetsongpos
            rep   #$30
            stx   dpInfo
            sty   dpInfo+2
            ldy   #4
            lda   [dpInfo],y
            and   #$00FF
            bne   :stop                ; the clip's pattern is over
            ldal  KBD
            bit   #$0080
            bne   :key
            dec   SndWait
            bne   :wait
            bra   :stop
:key        sep   #$20
            stal  KBDSTRB
            rep   #$20
:stop       jsl   NinjaTrackerPlus+6   ; NTPstop
            rep   #$30
:free       jmp   FreeSong

; SoundEntry: SndEntry = 1 if INTROSND.TXT gives INTRO.SND a label and the list has a
; row for it (GFXMAX songs on the logo screen, 16 on the text screen)
SoundEntry
            stz   SndEntry
            _OpenGS LblOpenRec
            bcc   :open
            rts
:open       lda   LblOpenRef
            sta   BylReadRef
            sta   CloseRef
            _ReadGS BylReadRec
            _CloseGS CloseRec
            ldx   BylXfer
            jsr   CutLine              ; TextLine, Y = length
            tya
            beq   :done
            ldy   #0                   ; keep at most 27 characters
:c          lda   TextLine,y
            sta   SndLabel,y
            iny
            iny
            cpy   #28
            bcc   :c
            stz   SndLabel+27
            lda   #16
            ldx   GfxMode
            beq   :max
            lda   #GFXMAX
:max        cmp   SongCount            ; room only if max > songs
            beq   :done
            bcc   :done
            inc   SndEntry
:done       rts

; ShowSndEntry: the intro sound's key and label on the row after the last song
ShowSndEntry
            lda   SongCount
            clc
            adc   #5
            asl
            tax
            lda   RowOffs,x
            sta   RowPos
            inc
            inc
            tax
            ldy   SongCount
            lda   KeyChars,y
            and   #$00FF
            jsr   PutChar
            lda   RowPos
            clc
            adc   #4
            tax
            lda   #SndLabel
            jmp   Print

SndEntry    dw    0
SndLabel    ds    30
LblOpenRec  dw    2
LblOpenRef  dw    0
            adrl  LblPath
LblPath     strl  '9:INTROSND.TXT'
SndWait     dw    0
SndOpenRec  dw    2
SndOpenRef  dw    0
            adrl  SndPath
SndPath     strl  '9:INTRO.SND'

; IntroWait: leave the intro up about 4 seconds, or until a key is pressed
IntroWait
            sep   #$20                 ; forget a key left over from booting
            stal  KBDSTRB
            rep   #$20
            lda   #240
            sta   IntroRow
:w          jsr   WaitFrame
            ldal  KBD
            bit   #$0080
            bne   :key
            dec   IntroRow
            bne   :w
            rts
:key        sep   #$20
            stal  KBDSTRB
            rep   #$20
            rts

IntroShown  dw    0
IntroRow    dw    0
IntroPtr    dw    0
TextRows    dw    $000,$080,$100,$180,$200,$280,$300,$380  ; text page row offsets
            dw    $028,$0A8,$128,$1A8,$228,$2A8,$328,$3A8
            dw    $050,$0D0,$150,$1D0,$250,$2D0,$350,$3D0

IntroOpenRec dw   2
IntroOpenRef dw   0
            adrl  IntroPath
IntroPath   strl  '9:INTRO.TXT'
IntroReadRec dw   4
IntroReadRef dw   0
            adrl  IntroBuf
            adrl  960
IntroXfer   adrl  0
IntroBuf    ds    962

; ------------------------------------------------------------------
; LoadPic: read LOGO.PIC onto the screen again (pixels, SCBs and palettes)
LoadPic
            _OpenGS LogoOpenRec
            bcs   :done
            lda   LogoOpenRef
            sta   LogoReadRef
            sta   CloseRef
            _ReadGS LogoReadRec
            _CloseGS CloseRec
:done       rts

; ------------------------------------------------------------------
; SongPic: if SONG.pic is next to SONG.ntp, show its top SCENE_LINES lines (pixels,
; their SCBs and palettes 9-15) in place of the driving scene. Carry clear if shown.
SongPic
            lda   PathLen              ; "9:NAME.ntp" -> "9:NAME.pic"
            sta   PicLen
            tax
            ldy   #0
            sep   #$20
            mx    %10
:c          lda   PathChars,y
            sta   PicChars,y
            iny
            cpy   PicLen
            bcc   :c
            lda   #'P'
            sta   PicChars-3,x
            lda   #'I'
            sta   PicChars-2,x
            lda   #'C'
            sta   PicChars-1,x
            rep   #$20
            mx    %00
            _OpenGS PicOpenRec
            bcc   :open
            sec
            rts
:open       lda   PicOpenRef
            sta   PicReadRef
            sta   PicMarkRef
            sta   CloseRef
            lda   #$2000               ; pixels of the scene lines
            sta   PicReadBuf
            lda   #SCENE_LINES*160
            sta   PicReadReq
            _ReadGS PicReadRec
            bcs   :bad
            lda   #32000               ; their SCBs
            sta   PicMark
            _SetMarkGS PicMarkRec
            bcs   :bad
            lda   #$9D00
            sta   PicReadBuf
            lda   #SCENE_LINES
            sta   PicReadReq
            _ReadGS PicReadRec
            bcs   :bad
            lda   #32256+288           ; palettes 9-15
            sta   PicMark
            _SetMarkGS PicMarkRec
            bcs   :bad
            lda   #$9E00+288
            sta   PicReadBuf
            lda   #7*32
            sta   PicReadReq
            _ReadGS PicReadRec
            bcs   :bad
            _CloseGS CloseRec
            lda   #2
            sta   SceneOn
            clc
            rts
:bad        _CloseGS CloseRec          ; part read: the menu reloads LOGO.PIC
            lda   #2
            sta   SceneOn
            sec
            rts

PicOpenRec  dw    2
PicOpenRef  dw    0
            adrl  PicPath
PicPath
PicLen      dw    0
PicChars    ds    34

PicReadRec  dw    4
PicReadRef  dw    0
PicReadBuf  dw    0,$E1
PicReadReq  adrl  0
            adrl  0

PicMarkRec  dw    3
PicMarkRef  dw    0
            dw    0                    ; base: from the start
PicMark     adrl  0

; ------------------------------------------------------------------
; Driving scene
;
; SceneStart: put the scene in the top SCENE_LINES lines (sky on palette 9, each
; road line on palette 10-13 by its depth band) and the car in the middle of the road
SceneStart
            ldx   #0
:copy       lda   SceneData,x
            stal  $E12000,x
            inx
            inx
            cpx   #SCENE_LINES*160
            bcc   :copy
            sep   #$20
            ldx   #0
            lda   #9
:scb1       stal  $E19D00,x
            inx
            cpx   #SKY_LINES
            bcc   :scb1
            ldy   #0
:scb2       lda   RoadSCB,y
            stal  $E19D00,x
            inx
            iny
            cpx   #SCENE_LINES
            bcc   :scb2
            rep   #$20
            ldx   #0
:pal        lda   SkyPals,x
            stal  $E19E00+288,x        ; palette 9
            inx
            inx
            cpx   #32
            bcc   :pal
            ldx   #0
:pal2       lda   RoadPals,x
            stal  $E19E00+320,x        ; palettes 10-13
            inx
            inx
            cpx   #128
            bcc   :pal2
            stz   CycleT
            stz   CycleWait
            stz   FrameNo
            stz   SkyStep              ; start the day at noon
            stz   RoadBase
            lda   #SKY_FRAMES-1
            sta   SkyWait
            lda   #CAR_MID
            sta   CarX
            sta   CarTarget
            lda   #90
            sta   CarTimer
            jsr   DrawCar
            lda   #1
            sta   SceneOn
            rts

CYCLE_FRAMES equ  3                    ; frames per road step
SKY_FRAMES  equ   40                   ; frames per sky step (SKY_STEPS steps a day)
CAR_MIN     equ   16                   ; car x range in bytes (road edges at ~6 and ~154)
CAR_RANGE   equ   96
CAR_MID     equ   80-{CAR_W/2}

; SceneTick: one frame of animation
SceneTick
            inc   FrameNo
            dec   SkyWait              ; time of day: next sky palette, road light level
            bpl   :road
            lda   #SKY_FRAMES-1
            sta   SkyWait
            lda   SkyStep
            inc
            cmp   #SKY_STEPS
            bcc   :step
            lda   #0
:step       sta   SkyStep
            tax
            lda   RoadLight,x
            and   #$00FF
            xba                        ; * 512: one set of RoadPals per level
            asl
            sta   RoadBase
            lda   SkyStep
            asl
            asl
            asl
            asl
            asl
            tay
            ldx   #0
:sky        lda   SkyPals,y
            stal  $E19E00+288,x        ; palette 9
            iny
            iny
            inx
            inx
            cpx   #32
            bcc   :sky
:road
            dec   CycleWait            ; move the road: next 4 palettes of RoadPals
            bpl   :car
            lda   #CYCLE_FRAMES-1
            sta   CycleWait
            lda   CycleT
            inc
            and   #3
            sta   CycleT
            xba                        ; * 256
            lsr                        ; * 128
            clc
            adc   RoadBase
            tay
            ldx   #0
:pal        lda   RoadPals,y
            stal  $E19E00+320,x        ; palettes 10-13
            iny
            iny
            inx
            inx
            cpx   #128
            bcc   :pal
:car
            dec   CarTimer             ; now and then, steer somewhere else
            bne   :steer
            jsr   Random
            and   #$007F
            cmp   #CAR_RANGE+1
            bcc   :inrange
            sbc   #CAR_RANGE/2
:inrange    clc
            adc   #CAR_MIN
            sta   CarTarget
            jsr   Random
            and   #$007F
            clc
            adc   #40
            sta   CarTimer
:steer
            lda   FrameNo              ; a byte (2 pixels) every other frame
            and   #1
            bne   :done
            lda   CarX
            cmp   CarTarget
            beq   :done
            bcc   :right
            dec   CarX
            jmp   DrawCar
:right      inc   CarX
            jmp   DrawCar
:done       rts

; DrawCar: draw the car at CarX over the stored scene, with a byte of scene on
; each side so the old car is wiped as it moves a byte at a time
DrawCar
            lda   #CAR_TOP*160-1
            clc
            adc   CarX
            sta   DcRow
            ldy   #0                   ; index into CarSpr / CarMask
            lda   #CAR_H
            sta   DcLines
            sep   #$20
            mx    %10
:row        ldx   DcRow
            lda   SceneData,x          ; left margin
            stal  $E12000,x
            inx
            lda   #CAR_W
            sta   DcCount
:col        lda   SceneData,x
            and   CarMask,y
            ora   CarSpr,y
            stal  $E12000,x
            inx
            iny
            dec   DcCount
            bne   :col
            lda   SceneData,x          ; right margin
            stal  $E12000,x
            rep   #$20
            mx    %00
            lda   DcRow
            clc
            adc   #160
            sta   DcRow
            sep   #$20
            mx    %10
            dec   DcLines
            bne   :row
            rep   #$20
            mx    %00
            rts

; WaitFrame: wait for the next vertical blank edge ($C019 bit 7; either polarity),
; giving up after a while so a missing signal can't stall the player screen
WaitFrame
            ldy   #0
:a          ldal  $E0C019
            bit   #$0080
            beq   :b
            dey
            bne   :a
            rts
:b          ldal  $E0C019
            bit   #$0080
            bne   :done
            dey
            bne   :b
:done       rts

; Random: A = next value of a 16-bit Galois LFSR
Random
            lda   Seed
            lsr
            bcc   :store
            eor   #$B400
:store      sta   Seed
            rts

Seed        dw    $ACE1
SceneOn     dw    0
PlayMode    dw    0
CycleT      dw    0
SkyStep     dw    0
SkyWait     dw    0
RoadBase    dw    0
CycleWait   dw    0
FrameNo     dw    0
CarX        dw    0
CarTarget   dw    0
CarTimer    dw    0
DcRow       dw    0
DcLines     dw    0
DcCount     dw    0

            put   App.Scene.s

; ------------------------------------------------------------------
; TryLogo: if LOGO.PIC is next to us and the songs fit, start QuickDraw II and
; put the picture on the super hi-res screen (GfxMode = 1)
TryLogo
            phb                        ; our bank, for pointers passed to tools
            phb
            pla
            and   #$00FF
            sta   MyBank
            lda   SongCount
            cmp   #GFXMAX+1
            bcc   :open
            rts
:open
            _OpenGS LogoOpenRec
            bcc   :opened
            rts
:opened
            lda   LogoOpenRef
            sta   EofRef
            sta   LogoReadRef
            sta   CloseRef
            _GetEOFGS EofRec
            bcs   :close0
            lda   EofVal+2
            bne   :close0
            lda   EofVal
            cmp   #$8000
            beq   :size
:close0     jmp   :close
:size
            PushLong #0                ; QuickDraw II's direct page: 3 pages in bank 0
            PushLong #$300
            PushWord MyUserId
            PushWord #$C015            ; locked, fixed, page-aligned, bank 0
            PushLong #0
            _NewHandle
            bcc   :gotdp
            pla
            pla
            jmp   :close
:gotdp      pla
            sta   dpPtr
            pla
            sta   dpPtr+2
            lda   [dpPtr]
            sta   QdDP
            PushWord QdDP
            PushWord #0                ; master SCB: 320 mode
            PushWord #160              ; max width in bytes
            PushWord MyUserId
            Tool  $204                 ; QDStartUp
            bcc   :qdok
            jmp   :close
:qdok
            lda   #1
            sta   QdOn
            _ReadGS LogoReadRec        ; straight onto the screen at $E1/2000
            bcs   :fail
            _CloseGS CloseRec
            sep   #$20                 ; mklogo.py marks a picture with a QR code by
            ldal  $E19DC8              ; a 'Q' in its first spare byte
            rep   #$20
            and   #$00FF
            cmp   #'Q'
            bne   :noqr
            lda   #1
            sta   HasQR
:noqr       sep   #$20                 ; and an 'S' in the second for the driving scene
            ldal  $E19DC9
            rep   #$20
            and   #$00FF
            cmp   #'S'
            bne   :noscn
            lda   #1
            sta   HasScene
:noscn
            PushWord #15
            Tool  $A004                ; SetForeColor: palette 0 colour 15
            PushWord #0
            Tool  $A204                ; SetBackColor
            PushWord #0
            Tool  $3804                ; SetSolidBackPat
            lda   #1
            sta   GfxMode
            rts
:fail       jsr   EndGfx
:close      _CloseGS CloseRec
            rts

; EndGfx: shut QuickDraw II down (if we started it) and go back to text
EndGfx
            lda   QdOn
            beq   :done
            Tool  $304                 ; QDShutDown
            stz   QdOn
            stz   GfxMode
            sep   #$20
            ldal  NEWVIDEO
            and   #$7F
            stal  NEWVIDEO
            rep   #$20
:done       rts

; ------------------------------------------------------------------
; text page offsets of rows 0-23
RowOffs     dw    $000,$080,$100,$180,$200,$280,$300,$380
            dw    $028,$0A8,$128,$1A8,$228,$2A8,$328,$3A8
            dw    $050,$0D0,$150,$1D0,$250,$2D0,$350,$3D0

HexDigits   asc   '0123456789ABCDEF'
KeyChars    asc   '123456789ABCDEFG'

TitleStr    asc   'NTPPlay - NinjaTracker+ song player'
            dfb   0
ScanStr     asc   'Looking for songs ...'
            dfb   0
ChooseStr   asc   'Choose a song:'
            dfb   0
NoSongsStr  asc   'No .ntp files next to NTPPlay'
            dfb   0
MenuKeyStr  asc   '1-9/A-G: play   Esc: quit'
            dfb   0
LoadingStr  asc   'Loading ...'
            dfb   0
BlankStr    asc   '                    '
            dfb   0
SongStr     asc   'Song:'
            dfb   0
PlayingStr  asc   'Playing (song loops)'
            dfb   0
LoadedStr   asc   'Loaded at $../....'
            dfb   0
PosStr      asc   'Position $..  Pattern $..'
            dfb   0
KeyStr      asc   'Press any key to quit'
            dfb   0
BackStr     asc   'Any key: back to the list'
            dfb   0
; at most 24 characters: the caption starts at column 26 on the logo screen
ErrOpenStr  asc   'Cannot open the song'
            dfb   0
ErrReadStr  asc   'Cannot read the song'
            dfb   0
ErrMemStr   asc   'Not enough memory'
            dfb   0
ErrPrepStr  asc   'NTPprepare rejected it'
            dfb   0
ErrCodeStr  asc   'Error code: $'
            dfb   0

; GS/OS parameter blocks
OpenRec     dw    2
OpenRef     dw    0
            adrl  PathBuf
PathBuf
PathLen     dw    0
PathChars   asc   '9:'
            ds    32

EofRec      dw    2
EofRef      dw    0
EofVal      adrl  0

ReadRec     dw    4
ReadRef     dw    0
ReadBuf     adrl  0
ReadReq     adrl  0
ReadXfer    adrl  0

HdrRec      dw    4                    ; reads the start of a song for its name
HdrRef      dw    0
            adrl  HdrBuf
            adrl  48
HdrXfer     adrl  0
HdrBuf      ds    48

CloseRec    dw    1
CloseRef    dw    0

LogoOpenRec dw    2
LogoOpenRef dw    0
            adrl  LogoPath
LogoPath    strl  '9:LOGO.PIC'

LogoReadRec dw    4
LogoReadRef dw    0
            adrl  $E12000
            adrl  $8000
            adrl  0

DirOpenRec  dw    2
DirOpenRef  dw    0
            adrl  DirPath
DirPath     strl  '9:'

DIRBUFSIZE  equ   40
DirEntRec   dw    7
DirEntRef   dw    0
            dw    0                    ; flags
DirBase     dw    1
DirDisp     dw    1
            adrl  DirNameBuf
            dw    0                    ; entry number
            dw    0                    ; file type
DirNameBuf  dw    DIRBUFSIZE
DirNameLen  dw    0
DirNameChars ds   DIRBUFSIZE-4

DirCloseRec dw    1
DirCloseRef dw    0

QuitRec     dw    2
            adrl  0
            dw    0

SongCount   dw    0
CurSong     dw    0
MenuI       dw    0
NameI       dw    0
RowPos      dw    0
DestOff     dw    0
CopyLen     dw    0
MulTmp      dw    0
MenuSP      dw    0
SavedBorder dw    0
BorderTmp   dw    0
SongHandle  adrl  0
ErrCode     dw    0
CurPattern  dw    0
CurPos      dw    0
ShownPat    dw    0
ShownPos    dw    0
GfxMode     dw    0
HasQR       dw    0
HasScene    dw    0
QdOn        dw    0
QdDP        dw    0
MyBank      dw    0
FileNames   ds    MAXSONGS*NAMESIZE
DispNames   ds    MAXSONGS*DISPSIZE
MyDirectPage ds   2
MyUserId    ds    2
