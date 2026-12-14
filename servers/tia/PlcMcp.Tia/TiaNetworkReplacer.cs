using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// <c>replace_network</c> of mcp-tia: one network of an FB, FC or OB is replaced by a network
    /// of the neutral Ladder. Openness has no call for it: the block is exported, one compile
    /// unit is substituted in its XML and the block is imported again; every other network keeps
    /// its XML as it was (measured in TESIS-TASK-C4-FACTIBILIDAD). It does not compile: after the
    /// import TIA Portal marks the block inconsistent until <c>compile_project</c> runs.
    /// </summary>
    public sealed class TiaNetworkReplacer
    {
        /// <summary>What the language model reads about the tool.</summary>
        public const string Description =
            "replace_network: replace one network of an FB, FC or OB of a TIA Portal V20 project with "
            + "a network of the neutral Ladder; index is the one export_block gives (from 1). Every "
            + "other network stays as it is, also those outside the neutral Ladder. In an FB the "
            + "network may only use variables the block already declares; in an OB only contacts and "
            + "coils over tags. Returns replaced, index and errors. The block must compile before, "
            + "and compile_project must run after. Do not use it to add or remove networks or to "
            + "change the interface: use import_block for a whole block.";

        private const string Platform = Platforms.Tia;

        private readonly ITiaBlockEngine _engine;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Action<string> _log;
        private readonly ILadderWriter _writer = new SimaticMlWriter();

        public TiaNetworkReplacer(ITiaBlockEngine engine, Func<Task<SessionOpenResult>> openSession, Action<string> log)
        {
            _engine = engine;
            _openSession = openSession;
            _log = log;
        }

        public async Task<ReplaceNetworkResult> ReplaceAsync(ReplaceNetworkInput input)
        {
            var result = new ReplaceNetworkResult { Index = input.Index };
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
            var exported = TempFile();
            var changed = TempFile();
            var name = input.BlockName;
            try
            {
                var blocks = _engine.ListBlocks(input.ProjectPath);
                var block = blocks.FirstOrDefault(candidate => string.Equals(candidate.Name, input.BlockName, StringComparison.OrdinalIgnoreCase));
                if (block == null)
                {
                    result.Errors.Add(ProjectErrors.Other(Platform, Messages.BlockNotInProject(input.BlockName, blocks.Select(candidate => candidate.Name))));
                    return result;
                }
                name = block.Name;
                var kind = TiaBlockTools.Kind(block.Kind);
                if (kind == BlockKinds.DataBlock)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.BlockWithoutLogic(name)));
                    return result;
                }
                if (!block.Consistent)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.BlockNotExportedNotCompiled(name)));
                    return result;
                }

                _engine.ExportBlock(input.ProjectPath, name, exported);
                var document = XDocument.Load(exported);
                var read = SimaticMlReader.Read(document);
                var indices = read.Networks.Select(network => network.Index).ToList();
                if (!indices.Contains(input.Index))
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, name, Messages.NetworkNotInBlock(name, input.Index, indices)));
                    return result;
                }

                var unit = Unit(read, kind == BlockKinds.Program, input, result.Errors);
                if (unit == null)
                {
                    return result;
                }
                SimaticMlNetworks.Replace(document, indices.IndexOf(input.Index) + 1, unit);
                document.Save(changed);
                _engine.ImportBlock(input.ProjectPath, changed);
                _engine.Save(input.ProjectPath);
                result.Replaced = true;
            }
            catch (Exception error)
            {
                result.Errors.Add(BlockToolInputs.BlockError(
                    Platform, name, Messages.NetworkNotReplaced(Platform, name, input.Index), BlockToolInputs.OneLine(error)));
            }
            finally
            {
                File.Delete(exported);
                File.Delete(changed);
            }
            _log($"[{Platform}] replace_network: {name} network {input.Index} {(result.Replaced ? "replaced" : "not replaced")}, {result.Errors.Count} errors");
            return result;
        }

        /// <summary>The compile unit of the new network, or null with the errors that prevent it.</summary>
        private XElement? Unit(LadderReadResult read, bool program, ReplaceNetworkInput input, List<PlcError> errors)
        {
            LadderBlock? scope;
            if (program)
            {
                scope = LadderNetworks.ForTags(input.Network, out var reason);
                if (scope == null)
                {
                    errors.Add(NetworkError(read.Name, input.Index, reason!));
                    return null;
                }
            }
            else if (read.NeutralInterface == null)
            {
                errors.Add(NetworkError(read.Name, input.Index, Messages.NetworkInterfaceOutside(read.Name)));
                return null;
            }
            else
            {
                scope = LadderNetworks.ForInterface(read.Name, read.NeutralInterface, input.Network);
            }
            var written = _writer.Write(scope);
            if (written.Errors.Count > 0 || written.Text == null)
            {
                errors.AddRange(LadderNetworks.Relocate(written.Errors, read.Name, input.Index));
                return null;
            }
            var unit = SimaticMlNetworks.Unit(XDocument.Parse(written.Text), 1);
            return program ? SimaticMlNetworks.Global(unit) : unit;
        }

        private static PlcError NetworkError(string block, int index, string message)
        {
            var error = BlockToolInputs.BlockError(Platform, block, message);
            error.Location.Network = index;
            return error;
        }

        // A name that does not exist yet: Openness refuses to export over a file.
        private static string TempFile() => Path.Combine(Path.GetTempPath(), "mcp-tia-" + Guid.NewGuid().ToString("N") + ".xml");
    }
}
