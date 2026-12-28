# Changelog

## 1.1.0 (2026-12-28)

Your own models, and your AI in other apps.

- **Add your own model.** In Settings → Models, paste a Hugging Face link or choose a GGUF file already on your computer. Your file stays where it is.
- **Compare models.** Put two side by side in Settings → Models to see what you gain and give up in size, memory, speed and test scores.
- **Choose the engine.** Run Simpld XL and XXL on Simpld’s engine or on llama.cpp, under the model’s Details. Mixture-of-experts models you add can use either too. On llama.cpp, XXL needs about 40 GB of memory.
- **Use your AI from other apps.** Settings → API gives you an OpenAI-compatible address and keys. Set how many requests run at once and how long each can be, for the server and for each key. It can stay on this computer, or open to your network, to your own devices anywhere through Tailscale, or to a public link through Tailscale or Cloudflare.
- **Learn skills and connectors.** Each page now has a short guide with a sample you can add and try.
- **Truer memory labels.** Simpld XL needs only about 6 GB of free memory on Simpld’s engine, and XXL about 8 GB, because they read from your SSD. The app no longer calls them too big for computers that run them, though they’re slower with less memory.
- **Mac.** The app is now signed, to fix Macs calling it “damaged”. The download page has the steps for opening it the first time. If it still won’t open on your Mac, please tell us on GitHub.
- **Anonymous usage counts.** At most once a day, Simpld adds to public counters on GitHub: that a copy is in use, whether it’s on Windows, Mac or Linux, and how many tokens it processed. No ID, chats, files or name. Turn it off in Settings → General → Privacy.

## 1.0.0 (2026-12-27)

Simpld’s first public release, out of beta.

### In this release
- **SSD streaming modes.** Choose Eco, Standard or Performance for Simpld XL and XXL in Settings, under Models. Eco also uses 2 fewer threads, and Performance 2 more. Simpld always leaves at least 2 CPU threads free.
- **Token stats.** Menu → Stats shows how many tokens you’ve processed, with a square for every day of the past year.
- **What’s new.** This changelog is in Settings, and opens by itself after an update brings new notes.
- A smaller character on the message box.
- A taller top bar, with window buttons that fill it.

### What Simpld does
- Chats with AI models that run on your own computer. Your chats stay on it.
- Five model sizes, from Simpld Small to Simpld XXL. The two largest read parts of the model from your SSD.
- Searches the web and works with your files and terminal, asking first when it should.
- Sees pictures, with the models that support it.
- Remembers short notes about you, which you can edit or turn off.
- Takes skills and connectors (MCP) to teach it new jobs.
