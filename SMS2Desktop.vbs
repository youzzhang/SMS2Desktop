Option Explicit

Dim fileSystem, shell, rootPath, scriptPath, configPath, commandText
Set fileSystem = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

rootPath = fileSystem.GetParentFolderName(WScript.ScriptFullName)
scriptPath = fileSystem.BuildPath(rootPath, "sms2desktop.py")
configPath = fileSystem.BuildPath(rootPath, "config.json")

If Not fileSystem.FileExists(scriptPath) Then
    MsgBox "找不到 sms2desktop.py：" & vbCrLf & scriptPath, vbExclamation, "SMS2Desktop"
    WScript.Quit 1
End If

If Not fileSystem.FileExists(configPath) Then
    MsgBox "找不到 config.json：" & vbCrLf & configPath, vbExclamation, "SMS2Desktop"
    WScript.Quit 1
End If

shell.CurrentDirectory = rootPath

commandText = "pyw.exe -3 " & Quote(scriptPath) & " --config " & Quote(configPath)
If TryRun(shell, commandText) Then
    WScript.Quit 0
End If

commandText = "pythonw.exe " & Quote(scriptPath) & " --config " & Quote(configPath)
If TryRun(shell, commandText) Then
    WScript.Quit 0
End If

MsgBox "没有找到 Python 3。请先运行 install.bat，或安装 Python 3 并确保 pyw.exe 或 pythonw.exe 在 PATH 中。", vbExclamation, "SMS2Desktop"
WScript.Quit 1

Function Quote(value)
    Quote = Chr(34) & Replace(value, Chr(34), Chr(34) & Chr(34)) & Chr(34)
End Function

Function TryRun(shellObject, commandText)
    On Error Resume Next
    Err.Clear
    shellObject.Run commandText, 0, False
    TryRun = (Err.Number = 0)
    Err.Clear
    On Error GoTo 0
End Function
