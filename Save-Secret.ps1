param([Parameter(Mandatory)][ValidateSet('lark-app','webhook')][string]$Kind)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
. (Join-Path $PSScriptRoot 'Credential.ps1')
if ($Kind -eq 'lark-app') {
    $target = Join-Path $PSScriptRoot 'secrets\lark-app-secret.dpapi'
    $title  = 'Lark bridge - save app secret'
    $prompt = "Paste the Lark app secret (Developer Console > Credentials & Basic Info)."
} else {
    $target = Join-Path $PSScriptRoot 'secrets\webhook-secret.dpapi'
    $title  = 'Lark bridge - save webhook secret'
    $prompt = "Paste the webhook secret your agent uses to verify requests."
}
$form = New-Object Windows.Forms.Form
$form.Text = $title; $form.StartPosition = 'CenterScreen'; $form.Size = New-Object Drawing.Size(560,260)
$form.FormBorderStyle = 'FixedDialog'; $form.MaximizeBox = $false; $form.TopMost = $true
$label = New-Object Windows.Forms.Label; $label.Text = $prompt; $label.Location = '15,15'; $label.Size = '520,70'
$box = New-Object Windows.Forms.TextBox; $box.UseSystemPasswordChar = $true; $box.Location = '15,95'; $box.Size = '520,25'
$ok = New-Object Windows.Forms.Button; $ok.Text = 'Save'; $ok.Location = '15,140'; $ok.Size = '130,36'
$cancel = New-Object Windows.Forms.Button; $cancel.Text = 'Cancel'; $cancel.Location = '160,140'; $cancel.Size = '130,36'
$cancel.Add_Click({ $form.Close() })
$ok.Add_Click({
    $v = $box.Text.Trim()
    if ($v.Length -lt 16 -or $v -match '\s') { [Windows.Forms.MessageBox]::Show('That does not look right (too short or contains spaces). Please copy it again.','Lark bridge') | Out-Null; return }
    try {
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        if (Test-Path -LiteralPath $target) { Copy-Item -LiteralPath $target ($target + '.bak-' + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
        [IO.File]::WriteAllText($target, (Protect-Credential $v))
        if ((Read-Credential $target) -ne $v) { throw 'Round-trip check failed.' }
        $box.Text = ''; $v = $null
        [Windows.Forms.MessageBox]::Show('Saved (encrypted, this Windows account only).','Lark bridge') | Out-Null
        $form.Close()
    } catch { [Windows.Forms.MessageBox]::Show("Save failed: $($_.Exception.Message)",'Lark bridge') | Out-Null }
})
$form.Controls.AddRange(@($label,$box,$ok,$cancel)); $form.AcceptButton = $ok
[void]$form.ShowDialog()
