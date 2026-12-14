using System;
using System.Collections.Generic;
using System.IO;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.SW.Blocks;
using Siemens.Engineering.SW.Tags;

namespace PlcMcp.Tia
{
    /// <summary>The read operations of <see cref="OpennessEngine"/> (C2).</summary>
    internal sealed partial class OpennessEngine : ITiaReadEngine
    {
        public TiaHardware ReadHardware(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var cpu = Cpu;
            var items = new List<DeviceItem>();
            Flatten(Station.DeviceItems, items);
            string? ip = null;
            foreach (var item in items)
            {
                var network = item.GetService<NetworkInterface>();
                if (ip == null && network != null && network.Nodes.Count > 0)
                {
                    var address = Attribute(network.Nodes[0], "Address");
                    ip = address.Length == 0 || address.StartsWith("<", StringComparison.Ordinal) ? null : address;
                }
            }
            var hardware = new TiaHardware(cpu.Name, cpu.TypeIdentifier ?? "", ip);
            foreach (var item in items)
            {
                // A module has an article number of its own, hangs from the rail and is not the
                // CPU. Built-in I/O of a compact CPU has no article number (measured).
                var type = item.TypeIdentifier ?? "";
                if (type.StartsWith("OrderNumber:", StringComparison.Ordinal) && !item.IsBuiltIn
                    && item.Name != cpu.Name && item.Container is DeviceItem)
                {
                    hardware.Modules.Add(new TiaModuleInfo(item.PositionNumber, item.Name, type));
                }
            }
            Tags(Software().TagTableGroup, hardware.Tags);
            return hardware;
        });

        public IReadOnlyList<string> DescribeStructure(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var lines = new List<string>();
            var cpu = Cpu;
            lines.Add($"cpu | {cpu.PositionNumber} | {cpu.Name} | {cpu.TypeIdentifier}");
            var items = new List<DeviceItem>();
            Flatten(Station.DeviceItems, items);
            foreach (var item in items)
            {
                // The raw tree, to see where Openness puts each thing.
                lines.Add($"item | {item.PositionNumber} | {item.Name} | {item.TypeIdentifier} | {item.Classification} | built-in {item.IsBuiltIn} | in {(item.Container as DeviceItem)?.Name}");
            }
            foreach (var item in items)
            {
                // A module is an item with an article number of its own that is not the CPU.
                var type = item.TypeIdentifier ?? "";
                if (type.StartsWith("OrderNumber:", StringComparison.Ordinal) && !item.IsBuiltIn && item.Name != cpu.Name)
                {
                    lines.Add($"module | {item.PositionNumber} | {item.Name} | {type} | {Addresses(item)}");
                }
            }
            foreach (var item in items)
            {
                var network = item.GetService<NetworkInterface>();
                if (network == null)
                {
                    continue;
                }
                foreach (var node in network.Nodes)
                {
                    lines.Add($"ip | {item.Name} | {node.NodeType} | {Attribute(node, "Address")} | mask {Attribute(node, "SubnetMask")} | subnet {node.ConnectedSubnet?.Name}");
                }
            }
            Tables(Software().TagTableGroup, lines);
            foreach (var block in AllBlocks(Software().BlockGroup))
            {
                lines.Add($"block | {block.Name} | {block.GetType().Name}{block.Number} | {block.ProgrammingLanguage} | consistent {block.IsConsistent} | protected {block.IsKnowHowProtected}");
                // Only data blocks expose their interface as objects; FB, FC and OB do not.
                if (block is DataBlock data && data.Interface != null)
                {
                    foreach (var member in data.Interface.Members)
                    {
                        lines.Add($"db-member | {block.Name} | {member.Name} | {Attribute(member, "DataTypeName")}");
                    }
                }
            }
            return (IReadOnlyList<string>)lines;
        });

        public void GenerateBlocksFromSource(string projectPath, string sourceFile) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var sources = Software().ExternalSourceGroup.ExternalSources;
            var name = Path.GetFileNameWithoutExtension(sourceFile);
            sources.Find(name)?.Delete();
            sources.CreateFromFile(name, sourceFile).GenerateBlocksFromSource();
            return true;
        });

        private static void Tags(PlcTagTableGroup group, List<TiaTagInfo> tags)
        {
            foreach (var table in group.TagTables)
            {
                foreach (var tag in table.Tags)
                {
                    tags.Add(new TiaTagInfo(table.Name, tag.Name, tag.DataTypeName ?? "", tag.LogicalAddress ?? ""));
                }
            }
            foreach (var child in group.Groups)
            {
                Tags(child, tags);
            }
        }

        private static void Tables(PlcTagTableGroup group, List<string> lines)
        {
            foreach (var table in group.TagTables)
            {
                lines.Add($"tagtable | {table.Name} | default {table.IsDefault} | tags {table.Tags.Count} | constants {table.UserConstants.Count}");
                foreach (var tag in table.Tags)
                {
                    lines.Add($"tag | {table.Name} | {tag.Name} | {tag.DataTypeName} | {tag.LogicalAddress}");
                }
            }
            foreach (var child in group.Groups)
            {
                Tables(child, lines);
            }
        }

        private static string Addresses(DeviceItem module)
        {
            var items = new List<DeviceItem> { module };
            Flatten(module.DeviceItems, items);
            var ranges = new List<string>();
            foreach (var item in items)
            {
                foreach (var address in item.Addresses)
                {
                    ranges.Add($"{address.IoType} {address.StartAddress}+{address.Length}");
                }
            }
            return ranges.Count == 0 ? "no addresses" : string.Join(", ", ranges);
        }

        /// <summary>An attribute Openness may not have for this object, as text.</summary>
        private static string Attribute(Siemens.Engineering.IEngineeringObject item, string name)
        {
            try
            {
                return Convert.ToString(item.GetAttribute(name), System.Globalization.CultureInfo.InvariantCulture) ?? "";
            }
            catch (Siemens.Engineering.EngineeringException error)
            {
                return "<" + error.GetType().Name + ">";
            }
        }
    }
}
