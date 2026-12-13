; Windows installer additions (README_INSTALLATION §3). The installer runs as administrator, so it
; can let the towns and the monitoring station talk on the LAN without anyone opening the firewall
; by hand: one inbound rule for mas-node.exe, limited to the local subnet.
!macro customInstall
  nsExec::Exec 'netsh advfirewall firewall delete rule name="MAS Lab"'
  nsExec::Exec 'netsh advfirewall firewall add rule name="MAS Lab" dir=in action=allow program="$INSTDIR\resources\mas-node\mas-node.exe" enable=yes profile=any remoteip=localsubnet'
!macroend

!macro customUnInstall
  nsExec::Exec 'netsh advfirewall firewall delete rule name="MAS Lab"'
!macroend
