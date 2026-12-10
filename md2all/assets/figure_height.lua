-- Cap image height so a figure and its caption fit on one page.
-- pandoc's LaTeX writer otherwise emits height=\textheight for every image.
-- The fraction comes from metadata `md2all-figure-height` (percent, default 60).
local frac = "60%"

function Meta(m)
  if m["md2all-figure-height"] then
    frac = pandoc.utils.stringify(m["md2all-figure-height"])
  end
end

function Image(img)
  if not img.attributes.height then
    img.attributes.height = frac
  end
  return img
end

return { { Meta = Meta }, { Image = Image } }
