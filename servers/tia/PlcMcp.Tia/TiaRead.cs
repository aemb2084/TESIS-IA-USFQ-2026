using System.Collections.Generic;

namespace PlcMcp.Tia
{
    /// <summary>One module of the station, without any Openness type.</summary>
    public sealed class TiaModuleInfo
    {
        public TiaModuleInfo(int slot, string name, string typeIdentifier)
        {
            Slot = slot;
            Name = name;
            TypeIdentifier = typeIdentifier;
        }

        public int Slot { get; }

        public string Name { get; }

        /// <summary>As Openness gives it: <c>OrderNumber:&lt;article&gt;/&lt;version&gt;</c>.</summary>
        public string TypeIdentifier { get; }
    }

    /// <summary>One PLC tag, without any Openness type.</summary>
    public sealed class TiaTagInfo
    {
        public TiaTagInfo(string table, string name, string dataType, string address)
        {
            Table = table;
            Name = name;
            DataType = dataType;
            Address = address;
        }

        public string Table { get; }

        public string Name { get; }

        /// <summary>As Openness names it: Bool, Int, or a user type between quotes.</summary>
        public string DataType { get; }

        /// <summary>Logical address (%I0.0); empty when the tag has none.</summary>
        public string Address { get; }
    }

    /// <summary>The CPU, the modules and the tags of a project, without any Openness type.</summary>
    public sealed class TiaHardware
    {
        public TiaHardware(string cpuName, string cpuTypeIdentifier, string? ip)
        {
            CpuName = cpuName;
            CpuTypeIdentifier = cpuTypeIdentifier;
            Ip = ip;
        }

        public string CpuName { get; }

        public string CpuTypeIdentifier { get; }

        /// <summary>Address of the first Ethernet node of the station; null when it has none.</summary>
        public string? Ip { get; }

        /// <summary>Items with an article number of their own, without the CPU and the rail.</summary>
        public List<TiaModuleInfo> Modules { get; } = new List<TiaModuleInfo>();

        public List<TiaTagInfo> Tags { get; } = new List<TiaTagInfo>();
    }

    /// <summary>
    /// What C2 reads from a TIA Portal project besides its blocks. Every call opens the project
    /// first if it is not the open one. The real implementation talks to Openness.
    /// </summary>
    public interface ITiaReadEngine
    {
        /// <summary>CPU, modules, IP address and tags of the project. It changes nothing.</summary>
        TiaHardware ReadHardware(string projectPath);

        /// <summary>
        /// The structure of the project as Openness gives it, one line per object with its
        /// fields separated by " | ": cpu, item, module, ip, tagtable, tag, block and db-member.
        /// For measurements; read_project gives it a contract.
        /// </summary>
        IReadOnlyList<string> DescribeStructure(string projectPath);

        /// <summary>
        /// Adds an external source file (SCL) to the project and generates its blocks, replacing
        /// a source of the same name.
        /// </summary>
        void GenerateBlocksFromSource(string projectPath, string sourceFile);
    }
}
