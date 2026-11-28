# Website redirect (GitHub Pages)

The AndroidLife site source and Vercel deploy live in the private repo
[`YuvrajSingh-mist/androidlife-website`](https://github.com/YuvrajSingh-mist/androidlife-website).

This folder only hosts a redirect so
https://yuvrajsingh-mist.github.io/AndroidLife/ keeps working and forwards
to https://androidlife-website.vercel.app/ (path, query, and hash preserved).

Harness setup (repo-relative paths, `$S` from `adb devices`, tested on
MacBook Air M1 2020 and Mac mini M4 2025 16 GB) is in the top-level
[README](../README.md).