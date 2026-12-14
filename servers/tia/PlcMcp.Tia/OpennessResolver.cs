using System;
using System.IO;
using System.Reflection;
using Microsoft.Win32;

namespace PlcMcp.Tia
{
    /// <summary>
    /// Openness refuses to run from a copy of Siemens.Engineering.dll, so the DLL is referenced
    /// where the installer put it and never copied to the output folder. At run
    /// time the CLR cannot find it, and the process resolves it from the registry key TIA Portal
    /// writes:
    ///
    ///   HKLM\SOFTWARE\Siemens\Automation\Openness\&lt;portal&gt;\PublicAPI\&lt;assembly version&gt;
    ///     Siemens.Engineering = &lt;full path of the DLL&gt;
    ///
    /// The handler must be installed before any method that mentions an Openness type is
    /// compiled by the JIT, which is why the entry points do not touch one.
    /// </summary>
    public static class OpennessResolver
    {
        private const string KeyPath = @"SOFTWARE\Siemens\Automation\Openness";
        private const string PortalVersion = "20.0";
        private const string AssemblyVersion = "20.0.0.0";
        private static bool _installed;

        public static void Install()
        {
            if (_installed)
            {
                return;
            }
            _installed = true;
            AppDomain.CurrentDomain.AssemblyResolve += Resolve;
        }

        /// <summary>The path the registry gives for an assembly of the Openness public API, or null.</summary>
        public static string? PathOf(string assemblyName)
        {
            using (var key = RegistryKey
                .OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64)
                .OpenSubKey($@"{KeyPath}\{PortalVersion}\PublicAPI\{AssemblyVersion}"))
            {
                var path = key?.GetValue(assemblyName) as string;
                return path != null && File.Exists(path) ? path : null;
            }
        }

        private static Assembly? Resolve(object sender, ResolveEventArgs args)
        {
            var name = new AssemblyName(args.Name).Name;
            if (name != "Siemens.Engineering" && name != "Siemens.Engineering.Hmi")
            {
                return null;
            }
            var path = PathOf(name);
            return path == null ? null : Assembly.LoadFrom(path);
        }
    }
}
