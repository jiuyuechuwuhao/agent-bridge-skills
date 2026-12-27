#!/bin/bash
mkdir -p ~/.aws-web-chrome
nohup "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9334 --user-data-dir=$HOME/.aws-web-chrome "https://quick.aws.com/sn/account/757681542263/start/chat" >/tmp/awsweb-chrome.log 2>&1 &
disown
