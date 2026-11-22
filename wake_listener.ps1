# JARVIS wake-word listener.
# Uses the speech recognizer built into Windows (offline - no audio leaves the PC)
# and prints "WAKE <confidence> <text>" when it hears "Hello Jarvis" / "Hey Jarvis".
# Lines starting with DBG are diagnostics (mic level, everything heard) that
# launcher.py writes to data\wake_debug.log. Started by launcher.py.

param([double]$MinConfidence = 0.5, [switch]$Stdin)

Add-Type -AssemblyName System.Speech
$culture = New-Object System.Globalization.CultureInfo("en-US")
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($culture)
if ($Stdin) {
    # launcher.py captures the chosen microphone itself (modern WASAPI audio) and
    # streams it here as 16 kHz, 16-bit mono PCM. Some laptop mics give the old
    # default-device path nothing but silence.
    # The recognizer insists on a seekable stream, so wrap stdin in one that
    # pretends to be (it only ever reads forward).
    Add-Type -TypeDefinition @"
using System; using System.IO;
public class ForwardOnlyStream : Stream {
    private readonly Stream inner; private long pos;
    public ForwardOnlyStream(Stream s) { inner = s; }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return long.MaxValue; } }
    public override long Position { get { return pos; } set { } }
    public override int Read(byte[] b, int o, int c) {
        int total = 0;  // block until the requested bytes arrive, so the recognizer never sees "end of audio"
        while (total < c) { int n = inner.Read(b, o + total, c - total); if (n <= 0) break; total += n; }
        pos += total; return total;
    }
    public override long Seek(long offset, SeekOrigin origin) { return pos; }
    public override void Flush() { }
    public override void SetLength(long v) { throw new NotSupportedException(); }
    public override void Write(byte[] b, int o, int c) { throw new NotSupportedException(); }
}
"@
    $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,
        [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
    $engine.SetInputToAudioStream((New-Object ForwardOnlyStream([Console]::OpenStandardInput())), $fmt)
} else {
    $engine.SetInputToDefaultAudioDevice()
}

# The wake phrases...
$phrases = New-Object System.Speech.Recognition.Choices
$phrases.Add([string[]]@("hello jarvis", "hey jarvis", "hi jarvis", "okay jarvis", "jarvis", "jarvis wake up", "wake up jarvis"))
$wake = New-Object System.Speech.Recognition.Grammar((New-Object System.Speech.Recognition.GrammarBuilder($phrases)))
$wake.Name = "wake"
$engine.LoadGrammar($wake)

# ...plus free dictation, so ordinary speech matches dictation instead of being
# forced onto a wake phrase. Dictation that contains "jarvis" (or how an accent
# may come out: javis, jervis, jarvi...) also counts as a wake-up.
$dictation = New-Object System.Speech.Recognition.DictationGrammar
$dictation.Name = "other"
$engine.LoadGrammar($dictation)
$soundsLike = '\b(jarvis|jarvi|javis|jervis|jarvis''s|charvis|jarviss)\b'

function Say([string]$line) { [Console]::Out.WriteLine($line); [Console]::Out.Flush() }

Register-ObjectEvent -InputObject $engine -EventName SpeechRecognized -SourceIdentifier rec | Out-Null
Register-ObjectEvent -InputObject $engine -EventName SpeechRecognitionRejected -SourceIdentifier rej | Out-Null
Register-ObjectEvent -InputObject $engine -EventName AudioLevelUpdated -SourceIdentifier lvl | Out-Null
$engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
Say "READY"

$maxLevel = 0
$lastReport = Get-Date
while ($true) {
    $e = Wait-Event -Timeout 2
    if ($e) {
        switch ($e.SourceIdentifier) {
            "lvl" { if ($e.SourceEventArgs.AudioLevel -gt $maxLevel) { $maxLevel = $e.SourceEventArgs.AudioLevel } }
            "rec" {
                $r = $e.SourceEventArgs.Result
                $text = $r.Text
                Say ("DBG heard [{0}] {1:N2} '{2}'" -f $r.Grammar.Name, $r.Confidence, $text)
                $isWake = ($r.Grammar.Name -eq "wake" -and $r.Confidence -ge $MinConfidence) -or
                          ($r.Grammar.Name -eq "other" -and $text -match $soundsLike)
                if ($isWake) { Say ("WAKE {0:N2} {1}" -f $r.Confidence, $text) }
            }
            "rej" {
                $r = $e.SourceEventArgs.Result
                if ($r -and $r.Text) { Say ("DBG rejected {0:N2} '{1}'" -f $r.Confidence, $r.Text) }
            }
        }
        Remove-Event -EventIdentifier $e.EventIdentifier
    }
    if (-not $Stdin -and ((Get-Date) - $lastReport).TotalSeconds -ge 15) {
        # (with -Stdin, launcher.py reports the mic level itself)
        Say ("DBG mic level (max of last 15s, 0-100): {0}" -f $maxLevel)
        $maxLevel = 0
        $lastReport = Get-Date
    }
}
