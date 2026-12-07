// Open a Blocks4Mic TIFF in Fiji/ImageJ before running this macro.
info = getMetadata("info");
if (info == "")
    exit("The current image has no Info metadata. Open a newly saved Blocks4Mic TIFF.");
print(info);
