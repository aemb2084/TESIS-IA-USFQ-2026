using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// The interface of an exported block. FB, FC and OB do not expose their interface as
    /// Openness objects (measured in TESIS-TASK-C2-FACTIBILIDAD): it is read from their SimaticML.
    /// </summary>
    public static class SimaticMlInterface
    {
        /// <summary>
        /// Input and InOut go to inputs; Output and the return value of a function to outputs;
        /// Static to statics. Temp and Constant are not part of the contract.
        /// </summary>
        public static BlockInterface Read(XDocument block)
        {
            var result = new BlockInterface();
            foreach (var section in block.Descendants().Where(element => element.Name.LocalName == "Section"))
            {
                // Only the direct sections of the block: the members of a timer have their own.
                if (section.Parent?.Parent?.Name.LocalName != "Interface")
                {
                    continue;
                }
                var target = Target(result, (string?)section.Attribute("Name"));
                if (target == null)
                {
                    continue;
                }
                foreach (var member in section.Elements().Where(element => element.Name.LocalName == "Member"))
                {
                    target.Add(new InterfaceVariable
                    {
                        Name = (string?)member.Attribute("Name") ?? "",
                        Type = (string?)member.Attribute("Datatype") ?? "",
                    });
                }
            }
            return result;
        }

        private static List<InterfaceVariable>? Target(BlockInterface result, string? section)
        {
            switch (section)
            {
                case "Input":
                case "InOut":
                    return result.Inputs;
                case "Output":
                case "Return":
                    return result.Outputs;
                case "Static":
                    return result.Statics;
                default:
                    return null;
            }
        }
    }

    /// <summary>
    /// <c>read_project</c> of mcp-tia: controller, modules, tags and blocks with their interface.
    /// It reads only: nothing is imported, compiled or saved. What cannot be read comes back in
    /// the common error format, never as a partial structure.
    /// </summary>
    public sealed class TiaProjectReader
    {
        private const string Platform = Platforms.Tia;
        private const string OrderNumber = "OrderNumber:";

        private readonly ITiaBlockEngine _blocks;
        private readonly ITiaReadEngine _reader;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Action<string> _log;

        public TiaProjectReader(
            ITiaBlockEngine blocks,
            ITiaReadEngine reader,
            Func<Task<SessionOpenResult>> openSession,
            Action<string> log)
        {
            _blocks = blocks;
            _reader = reader;
            _openSession = openSession;
            _log = log;
        }

        public async Task<ReadProjectResult> ReadAsync(ReadProjectInput input)
        {
            var result = new ReadProjectResult();
            var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
            if (wrong != null)
            {
                result.Errors.Add(wrong);
                return result;
            }
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            try
            {
                var hardware = _reader.ReadHardware(input.ProjectPath);
                var (catalog, firmware) = Article(hardware.CpuTypeIdentifier);
                result.Controller = new ControllerInfo { Name = hardware.CpuName, CatalogRef = catalog, Firmware = firmware, Ip = hardware.Ip };
                foreach (var module in hardware.Modules.OrderBy(module => module.Slot))
                {
                    result.Modules.Add(new ModuleInfo { Slot = module.Slot, CatalogRef = Article(module.TypeIdentifier).Catalog, Name = module.Name });
                }
                foreach (var tag in hardware.Tags)
                {
                    result.Tags.Add(new TagInfo { Name = tag.Name, Type = tag.DataType, Address = tag.Address, Scope = TagScopes.Controller });
                }
                foreach (var block in _blocks.ListBlocks(input.ProjectPath))
                {
                    result.Blocks.Add(Block(input.ProjectPath, block));
                }
            }
            catch (Exception error)
            {
                result = new ReadProjectResult();
                result.Errors.Add(ProjectOpenFailures.Error(Platform, BlockToolInputs.OneLine(error), Messages.ProjectNotRead(Platform)));
            }
            _log($"[{Platform}] read_project: {result.Modules.Count} modules, {result.Tags.Count} tags, {result.Blocks.Count} blocks, {result.Errors.Count} errors");
            return result;
        }

        /// <summary>
        /// Article number and version of an Openness type identifier
        /// (<c>OrderNumber:6ES7 511-1AK02-0AB0/V2.9</c>); any other identifier is returned whole.
        /// </summary>
        public static (string Catalog, string Firmware) Article(string typeIdentifier)
        {
            if (!typeIdentifier.StartsWith(OrderNumber, StringComparison.Ordinal))
            {
                return (typeIdentifier, "");
            }
            var article = typeIdentifier.Substring(OrderNumber.Length);
            var slash = article.IndexOf('/');
            return slash < 0 ? (article, "") : (article.Substring(0, slash), article.Substring(slash + 1));
        }

        private BlockStructure Block(string projectPath, TiaBlockInfo block)
        {
            var structure = new BlockStructure { Name = block.Name, Kind = TiaBlockTools.Kind(block.Kind), Language = block.Language };
            if (structure.Kind == BlockKinds.DataBlock)
            {
                return structure;
            }
            if (!block.Consistent)
            {
                // Openness refuses to export an inconsistent block; it is not even asked.
                structure.Note = Messages.BlockInterfaceNotCompiled(block.Name);
                return structure;
            }
            var file = Path.Combine(Path.GetTempPath(), "mcp-tia-" + Guid.NewGuid().ToString("N") + ".xml");
            try
            {
                _blocks.ExportBlock(projectPath, block.Name, file);
                structure.Interface = SimaticMlInterface.Read(XDocument.Load(file));
            }
            catch (Exception error)
            {
                structure.Note = Messages.BlockInterfaceNotRead(block.Name, BlockToolInputs.OneLine(error));
            }
            finally
            {
                File.Delete(file);
            }
            return structure;
        }
    }
}
