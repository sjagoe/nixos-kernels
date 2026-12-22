let
  maybeOverrideKernel = pkgs: version: hash:
    let
      inherit (pkgs) lib;

      major = lib.versions.major version;
      minor = lib.versions.minor version;

      kernelFor = version:
        let
          standardName = "linux_${major}_${minor}";
          hasKernel = pkgs ? "${standardName}";
        in
          if (hasKernel) then pkgs.${standardName} else
            null;
    in
      kernelFor version;
in
{
  generatePackages = system: hashes: pkgs:
    let
      inherit (pkgs) lib;
      versions = builtins.attrNames hashes;
      nameKernel = version: "linux_${builtins.replaceStrings ["."] ["_"] (lib.versions.majorMinor version)}";
      hash = version: hashes."${version}";
      kernelsByVersion = builtins.listToAttrs
        (builtins.map
          (version: { name = version; value = maybeOverrideKernel pkgs version (hash version); })
          versions);
    in
      (lib.listToAttrs
        (builtins.filter (item: item.value != null)
          (map
            (item: { name = nameKernel item.name; inherit (item) value; })
            (lib.attrsToList kernelsByVersion))));
}
