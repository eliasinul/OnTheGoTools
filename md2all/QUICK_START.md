# md2all Quick Start Guide

## 🚀 Installation (< 2 minutes)

```bash
cd OnTheGoTools/md2all
./setup.sh
```

This checks system dependencies and installs the tool. Done!

## 📝 Usage

```bash
# Basic conversion
md2all document.md

# With options
md2all document.md -o output.pdf --no-toc --margin 0.75in

# See all options
md2all --help
```

## ✅ Verify Installation

```bash
md2all OnTheGoTools/md2all/examples/example.md -o /tmp/test.pdf
echo "✓ Installation successful!"
```

## 📚 Documentation

- **[README.md](README.md)** — Full user guide
- **[INSTALL.md](INSTALL.md)** — Installation troubleshooting
- **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)** — Contributing guide
- **[STRUCTURE.md](STRUCTURE.md)** — Project organization

## 🛠 Common Tasks

```bash
# Run tests
pytest

# Format code
make format

# Check style
make lint

# See all tasks
make help
```

## 💡 Key Features

✓ Print-ready PDF styling  
✓ Math support ($...$, $$...$$)  
✓ Code syntax highlighting  
✓ Automatic title extraction  
✓ Customizable fonts/margins  
✓ No complex dependencies  

## 🤔 Something Not Working?

1. Check **[INSTALL.md](INSTALL.md)** troubleshooting section
2. Run `./setup.sh --system-only` to verify dependencies
3. Try direct module invocation: `python -m md2all.convert --help`

---

**Ready to convert?**
```bash
md2all your_document.md
```
